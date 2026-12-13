# Task review t0381（reviewer_focus: 测试）

- task：`t0381_domestic_content_sites_cli`
- spec：`docs/tasks/t0381_domestic_content_sites_cli/task.md`
- diff_anchor：`9da351b1f64b352d061455f18628bae58a03d9e7`
- target：`git diff 9da351b1f64b352d061455f18628bae58a03d9e7`
- round：1
- reviewed_at：2026-12-13T18:56:43+08:00

reviewed_scope: ba353af06c30f9e9

## Findings

### t0381_test_f0001 - WBI 签名测试用被测函数自算期望（循环 oracle），重排表与 w_rid 无独立金标准

- 严重度：important
- 锚点：AC-0003（按固定 64 位重排表计算 `mixinKey`、计算 `w_rid`）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:318-331`（`test_wbi_signing_rules`）
- 问题：`mixin` 只断言长度 32 且输入为 `a`\*32/`b`\*32 重复字符（:319-320），重排表任意错位/换序仍绿；期望 `w_rid` 由被测的 `encode_query` 与 `get_mixin_key` 现场计算后比较（:328-331），属自洽性检查而非规格向量。固定重排表若被改错，真实服务端验签必失败而本测试仍通过——AC-0003 该子句实际未验证。`%20` 与剔除 `[!'()*]` 有字面断言（:321-323），不受影响。
- 建议：用互异固定 `img_key`/`sub_key` 钉死字面 golden（`mixinKey` 字面值与完整 `w_rid` 字面值，期望独立于被测函数写死），禁止用 `get_mixin_key`/`encode_query` 生成期望。

### t0381_test_f0002 - AC-0005 已打勾但交付内无任何 173 实机执行证据

- 严重度：important
- 锚点：AC-0005（[deploy] 三站只读核心命令实机执行并记录脱敏输出）
- 位置：`docs/tasks/t0381_domestic_content_sites_cli/progress.md:26-63`、`docs/tasks/t0381_domestic_content_sites_cli/task.md` AC-0005 打勾行
- 问题：可测试性声明要求实施期在 `173` 逐站运行只读命令并记录脱敏执行输出与熔断回执；交付内实施笔记为「无」、收尾报告全为待执行模板项，diff 内 `173` 仅出现在 task.md 的 AC 行本身，无任何命令输出、回执或记录可复验。打勾无证据支撑（生产代码无 `173` 硬编码经 reviewer grep 复核成立，但实机执行子句无据）。
- 建议：将三站只读命令的脱敏输出与风控回执记录入交付（progress 或任务证据区），或撤回 AC-0005 打勾待实机完成后再勾。

### t0381_test_f0003 - AC-0001 的 schema 自省子句无交付测试（段头承诺与内容不符）

- 严重度：important
- 锚点：AC-0001（三个站点的全部子命令均可通过 `cbrowser-agent site schema <site>` 自省）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:170-189`
- 问题：段头注释称覆盖 registry/schema/profile，实际只有注册表断言（:173-178，其中 `assert adapter.actions` 为纯存在性断言）与 douyin 无 `--profile` CLI 断言（:181-189），无一条对三站执行 `site schema` 并断言全部子命令的用例。框架侧既存 schema 测试仅用注入的 demo adapter，不触达三站 `BUILTIN_ADAPTERS` 的 params 定义；reviewer 探针现跑三站 schema 均 code 0（18/13/13 个动作），但该证据未入交付测试，回归无网。
- 建议：补三站 `schema` CLI 用例，断言 code 0 且返回动作名集合与各 adapter 的动作名集合完全一致。

### t0381_test_f0004 - bilibili 禁写断言与 view 权益、字幕签名断言偏弱

- 严重度：minor
- 锚点：AC-0003（不暴露评论/点赞写命令或下载命令、view 权益字段、字幕签名）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:334-346`、`:386`；`src/backend/cbrowser/agent_executor/sites/bilibili.py:248-267`
- 问题：禁写用 `isdisjoint` 猜测 6 个名称，未按精确动作集或全 `level=read` 断言，新增同义写动作名可漏检；view 权益只测 `parse_view_rights` helper，未走 `_view` handler 输出；字幕签名只断言 URL 含 `wts=`/`w_rid=` 存在性。当前三站动作集经阅读均为只读精确集，未发现现行错误行为，故 minor。
- 建议：禁写改为精确动作名集合（或全 read level）断言；补 view handler 信封用例断言输出 `rights`；字幕签名断言由 f0001 的 golden 覆盖后可保留存在性断言。

### t0381_test_f0005 - 测试策略明列的抖音风控、bilibili AI 总结、知乎 Comment v5 无测试

- 严重度：minor
- 锚点：行为缺陷（上下文区测试策略明列项缺测；AC-0002/AC-0004 正文字面未逐条枚举该三项输出，故不按 AC blocking）
- 位置：`src/backend/cbrowser/agent_executor/sites/douyin.py:70-99`（`_fetch` 空体/`_raise_if_risk`）、`src/backend/cbrowser/agent_executor/sites/bilibili.py:350-364`（`_ai_summary`）、`src/backend/cbrowser/agent_executor/sites/zhihu.py:164-192`（`_comments` Comment v5）
- 问题：测试文件 grep 无 `verify_check`、空体响应、`ai-summary`、`comment_v5` 任何用例；handler 本体存在但策略承诺的风控熔断/ AI 总结解析/Comment v5 解析在交付测试中零覆盖，相关回归可静默通过。
- 建议：各补一条信封 fake handler 用例（抖音 `verify_check` 信号触发 `RiskBlockedError`、AI 总结 `summary` 映射、Comment v5 根/子评论归一化）。

## 结论

- 改测方向复核：无。本轮 diff 只新增 `tests/unit/test_t0381_domestic_content_sites.py`，未修改既有测试，无迁就实现的改测；危险模式扫描（恒真断言/删 expect/`.skip`/`.only`/`type: ignore`/条件跳过）均无命中，仅 f0004 的弱断言与 f0001 的循环 oracle 单独列出。
- 本轮新发现：5 条
- 未进表的提示：douyin `upload` 的 `--publish --confirm` 正向分支与可选封面推送（`douyin.py:539-574`）未测，AC-0002 只断言未确认分支，属可选覆盖扩展；bilibili `-403` 与已测 `-352` 同属一个风控分支（`bilibili.py:115-116`），可参数化补齐；FakeSession/FakeControl 分别位于 session/control 系统边界，fetch fake 返回 raw envelope 字符串并经 `runtime.parse_fetch_payload` 生产路径解析，handler 级测试真实触达生产逻辑（f0001 循环 oracle 除外），不构成 mock 误用。
- 总体判断：FAIL——AC-0005 打勾无实机证据、AC-0001 schema 子句与 AC-0003 固定重排表子句无有效交付测试支撑；其余 handler 测试经边界 fake 真实触达生产逻辑。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VOID，trust_prior。注册表与显式 `--profile` 有交付测试，但 schema 自省子句无一条三站交付用例，仅框架 demo adapter 测试与 reviewer 未入交付的探针现跑通过，打勾证据不足。
- AC-0002：TICK-VALID，re_verified。`sec_uid` 单位+handler 双测（拒前零 fetch）、`creator-works` 定时过滤单位+handler（`status=0` 与 `public_time > now`）、`creator-metrics` 19 位 ID 字符串保真 handler 用例、upload 默认草稿与 publish 未确认拒斥 handler 用例齐备，21 条测试重跑全过。
- AC-0003：TICK-VOID，trust_prior。`%20`/剔除字符/`-352`/412 熔断有真实断言，但固定重排表 `mixinKey` 与 `w_rid` 用被测函数自算期望，未钉独立金标准，该子句打勾无效。
- AC-0004：TICK-VALID，re_verified。问题回答 handler 用例以原始信封贯通生产 `parse_fetch_payload` 证明 19 位 ID 不截断（handler 不做 str 掩蔽）、`paging.next` 改写单位精确断言、`/feeds` 端点、搜索过滤非 `search_result` 卡、`40362` 熔断信号、`write-article` 默认草稿及 CLI 确认门禁（`session_calls == []`）均有真实触达生产断言。
- AC-0005：TICK-VOID，trust_prior。实机子句在交付内零记录（实施笔记与收尾报告均为模板空项），无脱敏输出可依赖；仅「无 173 硬编码」子句经 grep 复核成立。

coverage = 2/5

建议合并前人工抽查 trust_prior 项

verdict: FAIL

## Round 2 (2026-12-13T19:02:56+08:00)

reviewed_scope: e301ffbf8eb5bdfe

### 前轮 finding 复核

- `t0381_test_f0001`（WBI 循环 oracle）：已消除。`tests/unit/test_t0381_domestic_content_sites.py:337-356` 改为互异固定 `img_key`/`sub_key` 的字面 golden（`mixinKey` 与完整 `w_rid` 写死）；reviewer 以文档 64 位重排表独立硬编码验算（不 import 被测函数生成期望）：mixin `284d811bada9b0a303444c89d2103a85`、w_rid `9972e35c1322b0a4e59e956baa3cf979` 均与钉死常量一致，生产重排表（`src/backend/cbrowser/agent_executor/sites/bilibili.py:23-28`）与文档表全等。`%20` 与 `[!'()*]` 剔除断言保留（:344-348）。
- `t0381_test_f0002`（AC-0005 无实机证据）：已消除（trust_prior）。`docs/tasks/t0381_domestic_content_sites_cli/progress.md:33` 现记录三站只读实测：逐站命令、`ok:true`、登录态/非空/19 位 ID 字符串结果、`--allow-network-policy-mismatch` 说明与无写操作声明；reviewer grep 复核 `src/backend/` 无 `173`/`#96` 硬编码。记录形式为脱敏汇总而非逐条原始 JSON，见未进表提示。实机本身无法独立复验，故 AC-0005 记 `trust_prior`。
- `t0381_test_f0003`（schema 子句无测试）：修不彻底（换形式弱化）。`tests/unit/test_t0381_domestic_content_sites.py:537-550` 新增三站 `schema` CLI 用例（code 0、name、network_policy、代表动作子集），但断言为子集 `actions <= names` 而非前轮建议的与 adapter 动作集完全一致；reviewer 探针现跑三站 schema 与 adapter 动作集全等（douyin 18/18、bilibili 13/13、zhihu 13/13），行为本身正确，回归网残缺，降为本轮 minor `t0381_test_f0006`，不再 blocking。
- `t0381_test_f0004`（禁写/权益/字幕断言弱）：已消除。禁写改为精确只读动作集相等（`tests/unit/test_t0381_domestic_content_sites.py:359-365`）；view 权益补 handler 信封用例（:553-581，断言 `rights.pay`/`upower_exclusive`/`redirect_url` 与 aid 字符串化）；字幕在存在性断言外补捕获 URL 参数复算 `w_rid` 接线断言（:421-432），复算虽用被测编码函数，但仅验 handler 接线（签名参数与发送参数一致），签名数学由 f0001 golden 独立钉死，组合成立。
- `t0381_test_f0005`（抖音风控/AI 总结/Comment v5 缺测）：部分消除。bilibili `ai-summary` handler 用例（:584-600，断言 `summary` 映射与请求触达 conclusion 端点）与知乎 Comment v5 用例（:616-641，根评论归一化、`child_comment_count>0` 才拉子评论且仅拉一次、ID 字符串化）已补齐；抖音风控新用例（:603-613）走 `status_msg` captcha 正则分支触发 `RiskBlockedError`，但字面 `verify_check` 分支与空体分支仍未覆盖，见本轮 minor `t0381_test_f0007`。

本轮另核新用例有效性：`test_douyin_dm_send_peer_missing_refuses`（:644-656）与 `test_zhihu_write_answer_missing_entry_refuses`（:676-686）均为入口缺失时零 input/click 的真实负例；`test_douyin_upload_publish_verified`（:689-696）经 FakeSession click 置 URL 状态驱动 `content/manage` wait_for（:90-94、:78-83），未点击发布必失败；`test_douyin_like_verifies_state`（:659-673）正例 preset `aria-pressed=true` 且断言 click 调用、负例无节点时 `liked is False` 不谎报成功。FakeSession 状态敏感化经 reviewer 探针证伪：body 缺 `已保存` 时 wait_for 抛 `step_timeout`、extract `innerText.includes('继续编辑')` 返回 `False`，非恒真假绿。重跑 `tests/unit/test_t0381_domestic_content_sites.py` 31 条全过。

### 本轮新发现

### t0381_test_f0006 - schema CLI 测试仅断言代表动作子集，未钉与 adapter 动作集相等

- 严重度：minor
- 锚点：AC-0001（全部子命令可通过 `site schema` 自省）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:537-550`（`test_schema_cli_lists_all_three_sites`）
- 问题：仅断言每站 5-6 个代表动作是返回集子集（:550 `actions <= names`）；reviewer 探针证实当前生产三站 schema 与 adapter 动作集全等（18/13/13），故行为正确，但 schema 漏掉子集外任一动作（如 douyin `drafts`、zhihu `member`）时本测试仍绿。
- 建议：改为 `names == {a.name for a in adapter.actions}` 与注册表逐站比对（expected 子集可保留为文档）。

### t0381_test_f0007 - 抖音风控测试只覆盖 captcha 正则分支，verify_check 字面分支与空体分支仍无用例

- 严重度：minor
- 锚点：行为缺陷（spec 范围三站统一风控熔断含抖音 `verify_check`/空体签名失效；AC-0002 正文字面未逐条枚举）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:603-613`；`src/backend/cbrowser/agent_executor/sites/douyin.py:71-100`
- 问题：`status_msg="captcha verify required"` 命中正则分支（douyin.py:97-100）触发熔断，handler 接线真实；但字面 `verify_check` 分支（:95-96）与 `_fetch` 空体分支（:73-78）无用例，且断言未核 `signal`。该两分支回归（如空体被当正常数据）可静默通过。
- 建议：各补一条信封用例（`status_msg` 含 `verify_check` 断言 `signal == "verify_check"`；空体 envelope 断言 `empty_response`），或参数化合并。

## 结论

- 改测方向复核：无迁就实现的改测。测试文件相对 diff_anchor 全为新增、未改既有测试；轮间变更方向为收紧：WBI 改钉独立 golden（常量经文档重排表独立验算一致）、FakeSession wait_for/extract 改状态敏感（探针证伪缺标记必失败）、upload 未确认门禁补零推送/零输入断言（:312-314）。危险模式扫描无命中（grep 无 `.skip`/`.only`/`assert True`/`# type: ignore`/注释断言）。
- 本轮新发现：2 条（均为 minor）
- 未进表的提示：`test_douyin_like_verifies_state` 的 FakeSession 不建模 click→`aria-pressed` 状态迁移（节点预置 true），靠 click 调用断言与无节点负例兜底，属可选强化；wait_for 未知表达式仍默认 True（`tests/unit/test_t0381_domestic_content_sites.py:80-81`），当前被测路径均有状态敏感分支或调用断言覆盖；AC-0005 记录为脱敏汇总而非逐条原始 JSON、选择器 `#96` 与环境 `173` 的对应关系未说明，如需可补；registry 用例的 `assert adapter.actions` 存在性断言仍在（:194），已有 bilibili 精确集与 schema CLI 用例补充，不单独成 finding。
- 总体判断：PASS——前轮 3 项 important 均消除（f0003 降为 minor 残留）、AC 五条打勾均有真实测试或可信证据支撑；仅余 2 条 minor，不阻断。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站注册表 `domestic_direct`、三站 schema CLI code 0 且探针全等（18/13/13）、douyin 无 `--profile` 拒斥均有交付测试并现跑通过（子集断言弱化记 minor f0006）。
- AC-0002：TICK-VALID，re_verified。`sec_uid` 单位与 handler 双测（拒前零 fetch）、定时 `status=0`+`public_time>now` 过滤、19 位 ID 字符串保真、upload 默认草稿/未确认零推送/publish 正向验证齐备，31 条测试重跑全过。
- AC-0003：TICK-VALID，re_verified。WBI golden 经文档重排表独立验算一致、精确只读动作集、view handler 权益输出、字幕 `w_rid` 接线复算、`-352`/412 熔断均有真实断言。
- AC-0004：TICK-VALID，re_verified。19 位 ID 经 handler 信封不截断、`paging.next` 改写、`/feeds` 端点、搜索过滤、40362 熔断、Comment v5 根/子归一化、写操作确认门禁与 write-answer 缺入口拒斥均有真实触达。
- AC-0005：TICK-VALID，trust_prior。依赖 progress 脱敏实测记录（三站 status+search/hot 均 `ok:true`、长 ID 字符串保真、无写操作）；reviewer grep 复核生产代码无 `173`/`#96` 硬编码，实机环境本身无法独立复验。

coverage = 4/5

verdict: PASS

## Round 3 (2026-12-13T19:10:13+08:00)

reviewed_scope: 3fba4cb74b519ddb

### 前轮 finding 复核

- `t0381_test_f0006`（schema 子集断言）：已消除。`tests/unit/test_t0381_domestic_content_sites.py:575` 新增 `names == {a.name for a in adapters[site].actions}` 全等断言，子集断言（:573）保留为文档冗余；三站 schema 与 adapter 动作集全等有交付测试锁定，37 条重跑全过。
- `t0381_test_f0007`（抖音 verify_check/空体未覆盖）：分支已消除，残留 signal 弱断言见本轮 `t0381_test_f0008`。`test_douyin_verify_check_and_empty_body_branches`（:739-755）以 `search_nil_type=verify_check`（`status_code=0`，唯一触发源为 `douyin.py:95-96` 字面分支）断言 `RiskBlockedError`，空体 envelope 断言 `empty_response`（`douyin.py:73-78`），两分支均被真实触达。
- `t0381_code_f0010`（真实快照 attrs 契约，仅代码轴提出、测试侧复核）：已消除。`test_real_snapshot_attrs_contract`（:758-787）喂 `build_snapshot` 真实输出（DOM+AX 形状与 `refs.py:188-213` 产出路径一致）后断言 `find_ref_in` 按 `type=file`/`placeholder`/`contenteditable` 命中且 `aria-pressed` 在真实 attrs 中；`refs.py` `_DISPLAY_ATTR_KEYS` 扩白名单使该用例非恒真（修复前 attrs 仅 id/class，命中必空）。
- `t0381_code_f0011`（写回答编辑器复检/发布落点）：正向已消除，负分支残留见 `t0381_test_f0009`。`test_zhihu_write_answer_editor_diff_and_verify`（:823-835）以点击钩子建模「入口点击→新编辑器出现」（fake :98-102）并断言输入落入 diff 识别的新 `r-editor` 而非预存评论框（:827），提交钩子删编辑器（fake :108-110）使 `_verify_editor_closed` 真实通过；`test_zhihu_article_publish_verified`（:838-848）`state == published` 仅在 `/p/` 落点等待成功后返回，reviewer 探针证伪：钩子未触发（改 ref 名）时抛 `verification_failed`，wait_for `/p/` 分支（fake :80-81）状态敏感，非假绿。
- `t0381_code_f0012`（like/reply 后置验证误判）：负向已消除，顺序/正向覆盖残留见 `t0381_test_f0011`。`test_douyin_reply_preexisting_text_not_verified`（:790-806）预置正文已存在且 `editors_cleared=False`，断言 `verified is False` 并断言输入落评论框（`r-box`）非搜索框——旧「正文包含即成功」逻辑在此必假绿，公式（`douyin.py:551`）被真实区分；like 无按钮负例（:695-698）断言 `liked is False`，不再盲发按键报成功。
- `t0381_code_f0013`（精确遍交互性/dm peer 子串）：dm-send 已消除。`test_douyin_dm_send_substring_peer_refuses`（:809-820）以「张三推荐」子串会话断言 `target_not_found` 且零 input/click，旧裸文本子串定位必先点击 `r-other` 而失败；`find_ref_in` 裸文本遍交互限制由 reviewer 探针复核（静态「发布」在前返回按钮、无交互节点返回 None），无交付用例覆盖该顺序，见 `t0381_test_f0011`。

### 本轮新发现

### t0381_test_f0008 - verify_check 分支断言未核 signal，回执信号改名可静默通过

- 严重度：minor
- 锚点：行为缺陷（f0007 残留弱断言；spec 范围三站统一风控回执含 `verify_check` 信号）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:745-746`；`src/backend/cbrowser/agent_executor/sites/douyin.py:95-96`
- 问题：仅断言 `RiskBlockedError` 类型，未断言 `signal == "verify_check"`（f0007 建议含该项）。分支触发源唯一、类型断言真实，但 signal 若被改名/误挂 `douyin_risk`，消费端按信号分流的回执契约变化而本用例仍绿。空体分支已断言错误码（:755），两分支断言强度不一致。
- 建议：`with pytest.raises(RiskBlockedError) as exc:` 后加 `assert exc.value.signal == "verify_check"`，与 bilibili `-352`/知乎 `40362` 用例（:416、:522）口径一致。

### t0381_test_f0009 - write-answer 编辑器未出现负分支无用例（f0011 核心场景未锁）

- 严重度：minor
- 锚点：AC-0004（写回答目标须为回答编辑器）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:701-711`（仅入口缺失）、`:823-835`（仅正例）；`src/backend/cbrowser/agent_executor/sites/zhihu.py:359-362`
- 问题：现有负例覆盖「入口未命中」，正例覆盖「钩子建模新编辑器出现 + 输入新编辑器」；f0011 的核心探针场景「入口命中并点击、编辑器未出现、仅预存评论框」无交付用例。reviewer 探针证实现行为正确（`target_not_found` 且零 input，diff 逻辑在 fake wait_for 默认 True 下仍区分），但该 raise 分支若被改回退到首个 contenteditable，正例与入口缺失用例均不受影响。
- 建议：补一条负例：快照含「写回答」按钮与预存评论框、点击钩子不建编辑器（entry 用非钩子 ref 名），断言 `target_not_found` 且输入调用为空。

### t0381_test_f0010 - zhihu pin/comment handler 后置验证无 handler 用例

- 严重度：minor
- 锚点：行为缺陷（f0011 同类残余的 pin/comment 专属分支；AC-0004 写操作语义）
- 位置：`src/backend/cbrowser/agent_executor/sites/zhihu.py:402-406`（comment 验证失败）、`:419-423`（pin 配图输入缺失）；测试侧仅 CLI 确认门禁 `tests/unit/test_t0381_domestic_content_sites.py:542-553`
- 问题：pin 与 comment 均无 handler 级用例。fake 已备 `r-pin-entry`/`r-pin-editor`/`r-submit-pin` 钩子（:103-110）但无用例使用，钩子属未用脚手架。共享 helper（`_click_entry_and_find_editor`/`_verify_editor_closed`）已由 write-answer 正例间接覆盖，但 pin 配图定位失败抛错、comment 发送未验证抛 `verification_failed` 为各 handler 专属代码，reviewer 探针现跑两路径均正确，回归无网。
- 建议：各补一条 handler 用例：pin（发想法入口钩子建图→断言输入 `r-pin-editor` 并 submitted；配图模式可再补 file 输入缺失抛 `target_not_found`）、comment（钩子不回写正文/编辑器未清→断言 `verification_failed`）。

### t0381_test_f0011 - like 静态首候选顺序、reply 正向 verified、dm-read 精确 peer 负向均无用例

- 严重度：minor
- 锚点：行为缺陷（f0012/f0013 修复的区分性场景未入交付测试；spec 范围 `like`/`reply-comment`/`dm-read`）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:686-693`（like 按钮在首位、静态计数在后）、`:790-806`（reply 仅负例）、fake `editors_cleared` 默认值 `:138-139`；生产 `douyin.py:508-518`（扫描全部候选）、`:551`（reply 公式）、`:477-485`（dm-read 精确 peer）
- 问题：① like 用例按钮节点排在静态计数节点之前，旧「首候选即停」逻辑（f0012 探针：静态「1234 点赞」在前致假阴性）在该顺序下仍返回 True，扫描全部候选的修复未被区分。② reply 只有预存文本负例，正向 `verified True` 路径无用例，且依赖 fake `getattr(self, "editors_cleared", True)` 默认 True（点击发送也不建模编辑器清空），公式若被改恒 False 无用例拦截。③ dm-read 精确 peer 未命中抛错（f0013 建议项）无用例。三处现行为经 reviewer 探针均正确，故 minor。
- 建议：like 补静态计数节点在前的顺序用例断言 `liked/verified True` 且点击按钮 ref；reply 补正向用例（预正文不含目标文本、发送后正文出现断言 verified）；dm-read 补 peer 子串/缺失抛 `target_not_found` 负例。

## 结论

- 前轮 finding 复核：`t0381_test_f0006` 已消除；`t0381_test_f0007` 分支覆盖已消除、signal 断言残留为本轮 minor f0008。代码轴 f0010–f0013 的测试侧复核：真实快照契约、editor-diff 正例、article publish 落点、reply 预存文本拒斥、dm 子串 peer 拒斥均以状态敏感 fake（点击钩子建模 URL/快照迁移、wait_for 按 `已保存`/`content/manage`/`/p/` 分支判态）真实触达生产逻辑，reviewer 以钩子失效/顺序变化探针逐项证伪非恒真；残留负分支与顺序场景记 minor f0009–f0011。
- 改测方向复核：无迁就实现的改测。测试文件相对 diff_anchor 全为新增、未改任何既有测试；轮间变更均为收紧（schema 子集→全等、新增契约/负例用例）。FakeSession 新增点击钩子（新编辑器出现/提交删编辑器）属浏览器状态边界建模而非 mock 被测逻辑，但 `editors_cleared` 默认 True（:139）与 wait_for 未知表达式默认 True（:83）仍是假绿温床，对应正向路径缺口记于 f0011、未进表提示保留观察。危险模式扫描无命中（grep 无 `.skip`/`.only`/`assert True`/`# type: ignore`/注释断言）。
- 本轮新发现：4 条（均为 minor：f0008–f0011）
- 未进表的提示：`test_zhihu_article_publish_verified`（:838-848）仅断言 `state == published`，未显式断言发布点击与标题/正文输入；但 `published` 仅在 `/p/` 落点等待成功后返回（探针证伪钩子未触发必抛 `verification_failed`），且输入在 publish 分支前由草稿用例（:538-539）覆盖同一代码行，探针已确认等价区分，可选补显式 click 断言与 douyin 上传发布用例（:721）对齐。wait_for 未知表达式默认 True 的 fake 弱点在 write-answer 用例中被快照 diff 兜底（探针证伪），后续新 handler 用例沿用该 fake 时需注意。
- 总体判断：PASS——f0006/f0007 已消除（signal 残留 minor），f0010–f0013 修复均有真实触达生产逻辑的交付测试（契约/diff/落点/拒斥/子串拒斥逐项探针证伪），五条 AC 打勾均有可信测试或证据支撑；仅余 4 条 minor 覆盖缺口，现行为经探针均正确，不阻断。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站 `domestic_direct` 注册、schema CLI 全等断言（三站与 adapter 动作集一致，:575）、无 `--profile` 拒斥均有交付测试，37 条重跑全过。
- AC-0002：TICK-VALID，re_verified。`sec_uid` 双测、定时过滤、19 位 ID 保真、upload 草稿/未确认零副作用/发布落点（`content/manage` 状态等待）、verify_check/空体分支、真实快照 attrs 契约均有真实断言。
- AC-0003：TICK-VALID，re_verified。WBI 字面 golden、精确只读动作集、view handler 权益输出、字幕 `w_rid` 接线复算、`-352`/412 熔断有真实断言，37 条重跑全过。
- AC-0004：TICK-VALID，re_verified。19 位 ID 经信封不截断、`/feeds`、paging 改写、搜索过滤、40362、Comment v5、写文章草稿/发布落点（探针证伪）、write-answer 入口缺失拒斥与 editor-diff 正例、CLI 确认门禁齐备（负分支缺口记 minor f0009–f0010）。
- AC-0005：TICK-VALID，trust_prior。依赖 progress 三站只读实测脱敏记录（`ok:true`、长 ID 字符串、无写操作）；reviewer grep 复核生产 sites/refs 无 `173`/`#96` 硬编码，实机环境本身无法独立复验。

coverage = 4/5

建议合并前人工抽查 trust_prior 项

verdict: PASS

## Round 4 (2026-12-13T19:19:21+08:00)

reviewed_scope: 29d540822ddcf809

### 前轮 finding 复核

- `t0381_test_f0008`（verify_check signal 未断言）：仍存在。`tests/unit/test_t0381_domestic_content_sites.py:839-840` 仍仅断言 `RiskBlockedError` 类型，未断言 `signal`；reviewer 探针现跑该分支 `signal == "verify_check"`（`src/backend/cbrowser/agent_executor/sites/douyin.py:95-96`），生产行为正确，仅回执改名无回归网，minor 保留。
- `t0381_test_f0009`（write-answer 编辑器未出现负分支）：仍存在。负例仍只有入口缺失（`:725-735`），「入口点击后编辑器不出现」无交付用例；reviewer 探针（click 存根不建编辑器）现跑抛 `target_not_found` 且零 input（`zhihu.py:367-371`，10s 截止），行为正确、无网，minor 保留。本轮 positional 正例（`:763-777`）与稳定 ref 正例（`:917-929`）不覆盖该分支。
- `t0381_test_f0010`（zhihu pin/comment handler 无用例）：仍存在，未升格。pin/comment 仍无 handler 用例（仅 CLI 确认门禁）；reviewer 探针现跑：pin 正向 `submitted` 且输入落 `r-pin-editor`（`zhihu.py:424-443`）、comment 未清空时抛 `verification_failed`（`zhihu.py:416-420`）。comment 与抖音 reply 共用 `verify_text_submitted`（`runtime.py:821-832`），该 helper 门禁已由本轮 `test_douyin_reply_new_text_requires_cleared_editor`（`:790-801`）锁定，缺的仅知乎接线；AC-0004 正文字面未枚举 pin/comment 后置复检，行为探针正确，维持 minor。
- `t0381_test_f0011`（like 顺序/reply 正向/dm-read 负向）：部分消除。① like 静态首候选顺序仍无交付用例（按钮仍排首位 `:709-710`，本轮 inactive 用例为双 button `:781-784`）；探针静态节点在前、已 pressed 按钮在后现跑 `already_pressed` 且零 click（`douyin.py:496-502` 仅 button 候选），残留降为窄口 minor。② reply 正向已消除：`test_douyin_reply_cid_anchors_thread` 断言 `verified is True` 且点击 `r-reply-2`、不点击 `r-reply-1`（`:817-819`），cid 缺失负例断言 `target_not_found` 且零 input（`:829-830`）；正向的 `editors_cleared` 仍靠 fake 默认 True（`:160-161`），记观察。③ dm-read 精确 peer 负向仍无用例：探针子串 peer「张三」对「张三推荐」会话现跑抛 `target_not_found` 且零 click/input（`douyin.py:477-485`），行为正确、无网，minor 保留。
- `t0381_code_f0014`（positional refs 跨快照身份，测试侧复核）：生产修复已由交付测试锁定主体。`test_zhihu_write_answer_positional_refs_inline_editor`（`:763-777`）以每快照重编号 fake（`:90-104`）+ 编辑器 inline 插入（index 1），旧 ref-diff 逻辑在该场景抛 `target_not_found`（R3 code 探针结论），新 `backend_node_id` identity diff（`zhihu.py:324-372`、`runtime.py:978-991`）返回 `submitted`，可区分；reviewer 探针确认输入落新编辑器 ref `f0e1`。输入落点未被断言的残留弱断言见本轮 `t0381_test_f0012`。
- `t0381_code_f0015`（like inactive/他候选假阳性，测试侧复核）：已消除。`test_douyin_like_inactive_and_other_candidate_not_false_positive`（`:779-787`）以被点按钮 `aria-pressed=false`+`inactive` 类、他按钮 `active` 类断言 `liked is False`，旧「任一候选 active/子串」逻辑在此必 True，被真实区分（`douyin.py:504-513` aria 优先、class 按 token 分词）；`test_douyin_like_verifies_state` 补 `already_pressed` 幂等零 click 断言（`:715-717`）。
- `t0381_code_f0016`（reply/comment cleared 门禁，测试侧复核）：抖音侧已消除，知乎侧残留见 f0010。`test_douyin_reply_new_text_requires_cleared_editor`（`:790-801`）以新文本（发送钩子回写正文 `:131-132`）+`editors_cleared=False` 断言 `verified is False`，旧公式在此必 True；共享 helper 无条件要求清空（`runtime.py:821-832`，含 input 选择器 `:814-817`），知乎 comment 接线经探针正确但无交付用例。
- `t0381_code_f0017`（reply cid 锚定，测试侧复核）：已消除（交付层）。`test_douyin_reply_cid_anchors_thread`（`:804-830`）正例断言点击第二条回复按钮、负例断言 cid 未命中抛 `target_not_found` 且零 input（`douyin.py:566-603`）；cid 的 JS `findIndex` 由 fake `cid_index` 边界替代（`:158-159`），与既有 evaluate fake 口径一致，真实页面 JS 不在离线可达面，不另立案。

### 本轮新发现

### t0381_test_f0012 - positional refs 用例未断言输入落点 ref，错投他节点仍可 submitted

- 严重度：minor
- 锚点：行为缺陷（`t0381_code_f0014` 修复的定位正确性未在该场景断言；AC-0004 写回答目标）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:763-777`（断言在 `:775-776`）
- 问题：仅断言 `state == submitted` 与「存在一条 input 文本等于答案正文」，未断言该 input 的 ref 为新编辑器（positional 下应为 `f0e1`，reviewer 探针确认现行为落点正确）。旧逻辑在本场景抛错，故主体回归可区分；但「输入错投既有评论框/节点、identity 复检却按新编辑器通过」的变体在此仍绿。稳定 ref 场景的输入落点已由 `:929` 固定，缺口仅为 positional × 落点交叉项。
- 建议：`:775-776` 改为精确断言 `("input", ("f0e1", "答案正文")) in session.calls`（编辑器 inline 插入 index 1 的 positional ref），与 `:929` 口径对齐。

## 结论

- 前轮 finding 复核：`t0381_test_f0008`、`t0381_test_f0009`、`t0381_test_f0010` 仍存在（均 minor，探针证表现行为正确）；`t0381_test_f0011` 部分消除（reply 正向+c cid 锚定已锁，like 静态首序与 dm-read 负向仍缺）。代码轴 f0014–f0017 的测试侧复核：positional inline、like inactive/他候选、reply cleared-required、cid 锚定四项新用例均以状态敏感 fake 真实触达生产逻辑且可区分旧坏行为，41 条重跑全过；f0014 残留输入落点弱断言记 f0012、f0016 知乎接线残留记入 f0010。
- 改测方向复核：无迁就实现的改测。既有 `test_douyin_like_verifies_state` 的预期更新（already_pressed 零 click，`:715-717`）是收紧且对应 f0015 建议的幂等语义；FakeSession 新增 positional 重编号/inline 插入建模属真实快照契约收紧（`:90-104`），非弱化。危险模式扫描无命中（grep 无 `.skip`/`.only`/`assert True`/`# type: ignore`/注释断言）。
- 本轮新发现：1 条（minor：f0012）；f0008–f0011 残留项按原 ID 继续处置，不在本轮重复立案。
- 未进表的提示：cid 正向用例的 `verified is True` 依赖 fake `editors_cleared` 默认 True（`:160-161`）与发送钩子回写正文（`:131-132`）而非编辑器清空状态迁移；like「点击后 pressed 转 true」的正向迁移路径仍无用例（fake 不建模 click→`aria-pressed` 迁移，靠 already_pressed/inactive 两负正例夹逼），与 R2/R3 观察一致，不升格。173 环境实机证据沿 R3 口径（progress 脱敏记录），本轮未重跑真实平台。
- 总体判断：PASS——f0014–f0017 修复均有真实、可区分的交付测试（f0014 仅落点断言弱化 minor），五条 AC 打勾均有可信测试或证据支撑；仅余 f0008–f0012 五条 minor，现行为经探针逐项证实正确，不阻断。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站 `domestic_direct` 注册、schema CLI 与 adapter 动作集全等、无 `--profile` 拒斥均有交付测试，41 条重跑全过。
- AC-0002：TICK-VALID，re_verified。`sec_uid` 双测、定时过滤、19 位 ID 保真、upload 草稿/未确认/发布落点、verify_check/空体分支，及本轮 like inactive/他候选、reply cleared/cid 锚定新用例均真实断言（signal 弱断言记 minor f0008）。
- AC-0003：TICK-VALID，re_verified。WBI 字面 golden、精确只读动作集、view handler 权益输出、字幕 `w_rid` 接线复算、`-352`/412 熔断均有真实断言，本轮未回退。
- AC-0004：TICK-VALID，re_verified。19 位 ID、`paging.next` 改写、`/feeds`、搜索过滤、40362、Comment v5、写文章草稿/发布落点、确认门禁齐备；写回答 positional inline 修复有新用例+探针双证（落点断言弱记 f0012，pin/comment 与编辑器缺席负分支缺口记 f0009–f0010，均探针证实行为正确）。
- AC-0005：TICK-VALID，trust_prior。依赖 progress 三站只读实测脱敏记录（`ok:true`、长 ID 字符串、无写操作）；reviewer grep 复核生产 sites/refs 无 `173`/`#96` 硬编码，实机环境本身无法独立复验。

coverage = 4/5

建议合并前人工抽查 trust_prior 项

verdict: PASS

## Round 5 (2026-12-13T19:41:41+08:00)

reviewed_scope: f23f1c057315afb4

### 前轮 finding 复核

- `t0381_test_f0008`（verify_check signal）：已消除。`tests/unit/test_t0381_domestic_content_sites.py:869-877` 改 `pytest.raises(...) as excinfo` 并断言 `signal == "verify_check"`，回执改名 mutant 必失败，与 bilibili `-352`/知乎 `40362` 用例口径一致。
- `t0381_test_f0009`（write-answer 编辑器未出现负分支）：修不彻底，保留 minor 窄口。新增 `test_zhihu_write_answer_editor_absent_negative`（:1010-1020）以 `no_editor=True`（fake :124 点击不建编辑器）真实触达 `zhihu.py:369-373` 超时分支，断言 `target_not_found` 且零 input；但 fixture 仅含入口节点、无 R3 建议的预存评论框，fallback-to-first-contenteditable mutant 在该 fixture 下同样抛 `target_not_found` 且零 input，不被本 case 区分。reviewer 探针补预存评论框（`backend_node_id=2`）后生产同抛错且零 input，现行为正确，缺口仅 fixture 窄口。
- `t0381_test_f0010`（pin/comment handler）：部分消除，保留 minor 窄口至 pin 配图分支。comment 正/负例（:975-995，负例 `append_on_send=False` 区分无条件 submitted）与 pin 正向（:998-1007，断言输入落 `r-pin-editor` 且 submitted，并经延迟关闭轮询）已补齐；pin 配图分支（`zhihu.py:445-451` 推送后定位 file 输入、缺失抛错）suite 仍无 `images` 用例。reviewer 探针：有 file 输入时 `set_input_files`+submitted、无时 `target_not_found`，现行为正确。
- `t0381_test_f0011`（like 顺序/reply 正向/dm-read 负向）：已消除。like 静态首候选（:934-942，静态计数在前、已 pressed 按钮在后，断言 `via == "already_pressed"`，static-locate/首候选即停 mutant 必失败）；reply 正向已由 cid 用例锁定 `verified is True`（:853）；dm-read 缺失 peer（:1023-1031）断言抛 `target_not_found`，静默读当前会话 mutant 必失败。dm-read 子串 peer 交叉项未入 suite（探针 peer「张三」对「张三推荐」抛错；exact-name helper 由 dm-send 子串用例 :1053-1064 锁定），记未进表提示。
- `t0381_test_f0012`（positional 输入落点）：已消除。`test_zhihu_write_answer_positional_refs_inline_editor`（:809-810）新增精确断言 `("input", ("f0e1", "答案正文")) in session.calls`，与稳定 ref 场景口径对齐，错投他节点 mutant 必失败。

代码轴 f0018–f0021 的测试侧复核（逐条核对 FakeSession 状态敏感性）：

- `t0381_code_f0018`（延迟关闭轮询）：已锁。fake 提交点击置 `_close_countdown=2`（:136-140），`snapshot` 递减至 0 才删编辑器 900/901（:90-99）；write-answer editor-diff（:1067-1079）、pin（:998-1007）、positional（:795-810）三正例均经 submit click → `_verify_editor_closed` 轮询（`zhihu.py:388-402`），单快照 mutant 首轮仍见编辑器必抛 `verification_failed`，非 `wait_for` 默认 True 假绿。
- `t0381_code_f0019`（like 插入候选锚定）：已锁主体。fake `insert_pressed_on_click` 于 click 时向首插入 pressed 候选（backend 9，:146-150），用例（:921-931）断言 `liked is False`；生产以 `node_identity` 锚定被点节点并轮询其 pressed 态（`douyin.py:534`、`:550-555`，身份消失即停、不回退下标），scan-any/首候选 mutant 必返回 True 而失败。本 case 未开 `positional_refs`，verify-stage ref 串 mutant 靠 reviewer 探针覆盖（positional+insert 现跑 `liked: False` 且点击正确节点 `f0e0`），记未进表提示。
- `t0381_code_f0020`（server-reject/延迟渲染）：已锁。延迟渲染 fake pending+delay=2（:153-155）、正文第 2 次读取才 append（:191-199），用例（:961-972）`verified is True` 区分单次读取 mutant；server-reject 用例（:945-958）正文预存文本+`append_on_send=False`+`editors_cleared=True` 断言 `verified is False`，忽略 `pre_body` 的 mutant（`runtime.py:850-856` count 增长门禁）必假阳性。知乎 comment 负例共用同一 helper。
- `t0381_code_f0021`（cid 容器锚定）：已锁。cid 用例布局即 R4 探针 P6（c1 无回复按钮、c2 为目标、`r-reply-2`/`r-reply-3` 并存，:838-856 断言点 `r-reply-2` 不点 `r-reply-3`、输入落 `r-thread-editor`），fake 回复 click 插入线程编辑器 950（:141-145），生产容器区间+identity diff（`douyin.py:604-666`）；DOM/AX 下标 zip mutant（下标 1 → `r-reply-3`）必失败，cid 未命中负例断言零 input。

reviewer 独立重跑 `tests/unit/test_t0381_domestic_content_sites.py`：49 passed（41 + 本轮新增 8 条）。

### 本轮新发现

0 条新编号。f0009（fixture 缺预存评论框）、f0010（pin 配图分支无用例）窄口残留按原 ID 保留 minor，现行为经探针逐项证实正确，不重复立案。

## 结论

- 前轮 finding 复核：f0008、f0011、f0012 已消除；f0009、f0010 主体已补、窄口残留保留 minor（见上）。代码轴 f0018–f0021 均有状态敏感 fake 回归锁定：延迟关闭倒计时、延迟正文渲染、`append_on_send` toggle、insert-on-click 候选逐项可区分对应 mutant，非恒真。
- 改测方向复核：无迁就实现的改测。本轮变更为新增 8 条用例与断言收紧（signal 精确断言、positional `f0e1` 精确落点）；FakeSession 扩展均为系统边界状态建模且默认不改变既有语义（`append_on_send` 默认 True、`insert_pressed_on_click`/`delayed_render`/`no_editor` 默认 False、关闭倒计时仅知乎 submit 的 900/901）。危险模式扫描无命中（grep 无 `.skip`/`.only`/`assert True`/`# type: ignore`/注释断言，新断言均为相等/成员/调用记录精确断言）。
- 本轮新发现：0 条（f0009、f0010 窄口残留按原 ID 继续处置）
- 未进表的提示：dm-read 子串 peer 与 like positional+insert 两交叉项未入 suite（探针均证实生产正确，helper/锚定主体已由他用例锁定）；cid 正向 `verified is True` 仍依赖 fake `editors_cleared` 默认 True（:185-186），但 cleared-required 负例与 server-reject 用例已三角锁定公式三要素；`wait_for` 未知表达式默认 True 的 fake 弱点（:82-83）仍在，本轮新用例均不单独依赖它（延迟关闭走 snapshot 倒计时、延迟渲染走 extract 延迟、cid/like 走快照身份）。
- 总体判断：PASS——f0008–f0012 主体均以真实可区分用例锁定，f0018–f0021 回归测试逐项状态敏感可区分旧坏行为，五条 AC 打勾均有可信测试或证据支撑；仅余 f0009、f0010 两条窄口 minor（现行为探针正确），不阻断。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站 `domestic_direct` 注册、schema CLI 与 adapter 动作集全等、无 `--profile` 拒斥均有交付测试，49 条重跑全过。
- AC-0002：TICK-VALID，re_verified。`sec_uid` 双测、定时过滤、19 位 ID 保真、upload 草稿/未确认/发布落点齐备；verify_check 分支现断言 `signal`（f0008 已消除），like 插入候选/server-reject/延迟渲染新回归均真实区分（f0019、f0020 已锁）。
- AC-0003：TICK-VALID，re_verified。WBI 字面 golden、精确只读动作集、view handler 权益输出、字幕 `w_rid` 接线复算、`-352`/412 熔断均有真实断言，本轮未回退。
- AC-0004：TICK-VALID，re_verified。19 位 ID、`paging.next` 改写、`/feeds`、搜索过滤、40362、Comment v5、写文章草稿/发布落点、确认门禁齐备；positional 输入落点现精确断言 `f0e1`（f0012 已消除），pin/comment handler 与延迟关闭轮询有新用例（f0010 主体、f0018 已锁，fixture/配图窄口残留记 minor，探针证实行为正确）。
- AC-0005：TICK-VALID，trust_prior。依赖 progress 三站只读实测脱敏记录（`ok:true`、长 ID 字符串、无写操作）；reviewer grep 复核生产 sites/refs 无 `173`/`#96` 硬编码，实机环境本身无法独立复验。

coverage = 4/5

建议合并前人工抽查 trust_prior 项

verdict: PASS

## Round 6 (2026-12-13T19:53:54+08:00)

reviewed_scope: ba884b238ffc7fa6

### 前轮 finding 复核

- `t0381_test_f0009`（write-answer 编辑器未出现负分支 fixture 缺预存评论框）：已消除。`test_zhihu_write_answer_editor_absent_negative`（`tests/unit/test_t0381_domestic_content_sites.py:1012-1023`）fixture 现含 `backend_node_id=2` 预存评论 contenteditable（:1017），`no_editor=True` 使入口点击不建编辑器（fake :124）；身份差分跳过 before_ids 既有节点（`src/backend/cbrowser/agent_executor/sites/zhihu.py:359`），断言 `target_not_found` 且零 input——fallback 到首个 contenteditable 的 mutant 必先 input 再在关闭复检/错误码上失败，双断言可区分。
- `t0381_test_f0010`（pin/comment handler 后置验证）：部分消除，pin 配图分支保留同 ID minor。comment 正/负例与 pin 无图正向维持（R5 已锁）；带 `images` 的 pin 分支（`src/backend/cbrowser/agent_executor/sites/zhihu.py:441-451`）suite 仍无用例（pin 用例 :1000-1009 未传 `images`）。reviewer 探针现跑两分支均正确：有 file 输入节点时 `set_input_files(r-file, [/exchange/uploads/pic.png])` + 输入 `r-pin-editor` + `submitted`；无 file 输入时抛 `target_not_found` 且零 input/set_input_files。FakeControl 默认注入（:252）、FakeSession `set_input_files` 记录（:169-171）已备齐，缺的仅交付用例，维持 minor 不重复立案。
- `t0381_code_f0022`（2000 字截取窗外计数，测试侧复核）：生产已修，交付测试未锁，见本轮 important `t0381_test_f0013`。`verify_text_submitted` 改读 `full_body_text` 未截断正文（`src/backend/cbrowser/agent_executor/sites/runtime.py:744-749`、`:863-866`），zhihu/douyin 调用方 pre_body 同改（`zhihu.py:423`、`douyin.py:581`）。reviewer 忠实切片语义探针：当前生产在正文 >2000 字符、评论追加于窗外时 `submitted`，证明修复本身正确；但交付 fake 不截断（见 f0013），旧切片逻辑 mutant 在交付套件下仍通过。
- `t0381_code_f0023`（selector miss = cleared，测试侧复核）：生产已修，交付测试未锁，见本轮 minor `t0381_test_f0014`。`editor_node_cleared` 的 JS 三元改 `: true`（`runtime.py:840-846`），代码检查正确；无 anchored 编辑器发送后卸载的交付用例。

reviewer 独立重跑 `tests/unit/test_t0381_domestic_content_sites.py`：50 passed（含新增长页用例 1 条）。

### 本轮新发现

### t0381_test_f0013 - 长页 comment 测试不区分旧切片逻辑：fake 切片分支未截断，f0022 回归无交付锁

- 严重度：important
- 锚点：AC-0004（知乎 `comment` 写后验证在长回答页的准确性）；`t0381_code_f0022` 测试侧残余；危险模式「mock 掩盖失败」（fake 与被测 JS 截取语义分叉）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:1026-1035`（`test_zhihu_comment_long_page_beyond_slice_window`）、`:191-201`（FakeSession.extract 切片分支）；对照 `src/backend/cbrowser/agent_executor/sites/runtime.py:737-742`（真实 `innerText.slice(0, 2000)`）、`:744-749`（`full_body_text`）
- 问题：用例正文 4000 字符、断言 `state == submitted`，表面锁定「窗外追加计数」，但 fake 对含 `innerText.slice(0, 2000)` 的表达式返回 `f"{url}\n{title}\n{self.body}"` 未截断全文（:201），与真实 JS 按 DOM 序截取的语义分叉。reviewer 变异探针实证：baseline 通过；把计数路径改回旧切片逻辑（`full_body_text` 路由到 `page_snapshot_text`）经交付 fake **仍 PASS**；换忠实截断 fake 后当前生产 PASS、旧逻辑 mutant FAIL `verification_failed`。全套件仅此一条 >2000 字符正文用例，即 f0022 修复在交付测试中零区分力，改回切片计数静默全绿（假阴性重试重复评论风险回归）。生产代码本身经忠实探针正确，缺陷在测试锁/fake 保真度，但按测试轴「AC 子行为无有效测试 + mock 掩盖失败」定级 blocking。
- 建议：fake 切片分支按真实 JS 只截断 `innerText` 部分返回 `self.body[:2000]`（url/title 前缀不变，与 `runtime.py:740` 一致），重跑确认当前生产通过、切片 mutant 失败；可顺带补抖音 reply 长页用例（共用 `verify_text_submitted`，`douyin.py:581`、`:673`）。

### t0381_test_f0014 - f0023 selector-miss 语义无区分测试：fake 对新旧三元表达式恒返回 True

- 严重度：minor
- 锚点：行为缺陷（`t0381_code_f0023` 测试侧残余；AC-0004 写路径附带项，生产 JS 经检查正确，故不 blocking）
- 位置：`tests/unit/test_t0381_domestic_content_sites.py:185-186`（fake editors 分支）；`src/backend/cbrowser/agent_executor/sites/runtime.py:840-846`
- 问题：fake 见 `return e ? !(` 即返回 `editors_cleared` 属性（默认 True），不建模 `querySelector` 命中/未命中；reviewer 探针证实旧 `: false` 与新 `: true` 表达式经 fake 均得 `True`。现有 `editors_cleared=False` 用例（:828、:1052）的编辑器 attrs 均为空，走无锚点全页 fallback（`runtime.py:838-839`），不触 selector-miss 分支。触发面窄（anchored 编辑器发送后卸载）且 cleared 主门禁已由 fallback 负例锁定，故 minor。
- 建议：fake 按快照 attrs 建模 querySelector 命中并提供 send 后卸载钩子，或在边界 fake 内显式区分 miss 三元语义；补一条 anchored（placeholder/id）编辑器卸载 + 计数增长断言 submitted 的用例。

## 结论

- 前轮 finding 复核：`t0381_test_f0009` 已消除（预存评论框 fixture + 零 input 双断言可区分 fallback mutant）；`t0381_test_f0010` 主体维持、pin 配图分支保留同 ID minor（探针证实两分支生产正确，交付无 `images` 用例）。代码轴 f0022/f0023 生产修复经忠实探针/代码检查成立，但交付测试锁缺失分别记 f0013（important）/f0014（minor）。
- 改测方向复核：无迁就实现的改测。既有断言未删未弱化（grep 无 `.skip`/`.only`/`assert True`/`# type: ignore`/注释断言）；本轮变更为收紧型：f0009 fixture 补预存节点、新增长页用例、fake 新增 full-body 分支（:199-200，如实建模新 JS）。唯 fake 切片分支未随长页语义收紧、仍返回全量正文，构成 f0013。新断言无恒真/存在性冒充：长页用例 `submitted` 经真实 handler 计数路径、f0009 零 input 为调用记录精确断言。
- 本轮新发现：2 条（important 1：`t0381_test_f0013`；minor 1：`t0381_test_f0014`；另保留 `t0381_test_f0010` 同 ID minor）
- 未进表的提示：抖音 reply 长页路径无交付长页用例（与知乎共用 helper，fake 切片保真修复后由知乎用例锁定 helper，reply 接线经代码检查 `douyin.py:581`、`:673` 同改 full-body）；`wait_for` 未知表达式默认 True 的 fake 弱点（:82-83）仍在，本轮新用例不单独依赖它。
- 总体判断：FAIL——f0022 生产修复正确但其长页回归测试在交付 fake 下不区分新旧逻辑（变异探针实证旧切片 mutant 通过），测试层 AC-0004 打勾无有效锁支撑；f0009 已消除、f0010/f0014 为 minor。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站 `domestic_direct` 注册、schema CLI 全等、无 `--profile` 拒斥均有交付测试，50 条重跑全过。
- AC-0002：TICK-VALID，re_verified。`sec_uid` 双测、定时过滤、19 位 ID 保真、upload 草稿/未确认/发布落点齐备；reply 共用验证 helper 的长页锁缺口记 f0013（锚 AC-0004 写路径），不作废本条字面子句。
- AC-0003：TICK-VALID，re_verified。WBI 字面 golden、精确只读动作集、view 权益、字幕接线复算、`-352`/412 熔断均有真实断言，本轮未回退。
- AC-0004：TICK-VOID，re_verified。`/feeds`、paging 改写、搜索过滤、40362、Comment v5、写文章草稿/发布、确认门禁与 f0009 负分支维持成立；但 f0022 长页验证的交付测试经变异探针证明不区分旧切片逻辑（fake 切片分支未截断，旧 mutant 仍通过），该子行为打勾在测试层无有效锁。
- AC-0005：TICK-VALID，trust_prior。依赖 progress 三站只读实测脱敏记录（`ok:true`、长 ID 字符串、无写操作）；实机环境本身无法独立复验，生产代码无环境名硬编码经 grep 复核。

coverage = 4/5

verdict: FAIL

## Round 7 (2026-12-13T20:14:24+08:00)

reviewed_scope: e4160b62cd4c792a

### 前轮 finding 复核

- `t0381_test_f0013`（长页 fake 切片未截断、旧逻辑不区分）：已消除。fake 切片分支现真截断（`tests/unit/test_t0381_domestic_content_sites.py:211-222`，仅截 `innerText` 部分 `body[:2000]`、url/title 前缀不变，与生产 `page_snapshot_text` 一致 `src/backend/cbrowser/agent_executor/sites/runtime.py:737-742`；全文分支 `:219-220` 对精确全文表达式返回整 body）。reviewer 变异探针（运行时 monkeypatch，不改文件）：baseline 两条长页用例均 PASS；把计数路径改回切片窗（`full_body_text` 路由到 `page_snapshot_text`，即 R6 mutant）后，知乎长页（`:1047-1056`）FAIL `SiteError: comment submission could not be verified`、抖音 reply 长页（`:1097-1108`，调用方 `douyin.py:581` 捕获全文、`:673` 验证）FAIL 断言（`verified is True` 不成立）——旧逻辑在本 fake 下必红，f0022 回归已由交付套件锁定。
- `t0381_test_f0014`（selector-miss 语义无区分测试）：修不彻底，保留同 ID minor。fake 新增锚定分支（`:191-204`）意图按生产 JS 三元字面量建模 hit/miss，但其两条正则（`:195` miss 字面量、`:196` placeholder）对生产实际表达式均不匹配：reviewer 捕获真实运行时表达式 `…querySelector("[placeholder=\"\u5199\u8bc4\u8bba\"]")… .trim() : true; …`（`runtime.py:841-842` 经外层 `json.dumps` 转义引号与中文），两正则实测均返回 `None`，hit 与 miss 均落回 `editors_cleared` 属性（哨兵 `False` 时两者同返回 `False`，默认 `True` 时同返回 `True`）；卸载钩子（`:151-156`）对结果无影响。变异探针：仅把三元字面量 `: true` 改 `: false`（其余构造同生产）后 `test_zhihu_comment_editor_unmount_selector_miss`（`:1059-1068`）仍 PASS（注：强制 `editor_node_cleared` 恒假会失败，那只证明用例依赖 cleared 为真，不证明字面量敏感）。生产字面量本身经检查正确（`runtime.py:842` 为 `: true`），且 cleared 主门禁已由 `editors_cleared=False` 负例锁定（如 reply 预存文本 `:1122-1138`），触发面窄（anchored 编辑器发送后卸载），维持 R6 的 minor 定级，不阻断。建议：fake 先对捕获的 querySelector 引号参数做 JSON 解码再解析 placeholder（处理 `\"` 与 `\uXXXX`），miss 正则改匹配 `.trim() : (true|false)`，随后 `: false` mutant 必须使该用例失败。
- `t0381_test_f0010`（pin 配图分支无用例）：已消除。`test_zhihu_pin_with_images_and_missing_file_input`（`:1071-1094`）正向断言 `submitted` 且精确的 `set_input_files(r-file, [/exchange/uploads/pic.png])`（`:1082-1083`）；缺 file 输入节点时断言 `target_not_found` 且零 input/set_input_files（`:1093-1094`），触达 `zhihu.py:445-451` 专属分支。reviewer 探针：模拟守卫被忽略（locate 恒返回 `r-file`）时该用例 FAIL（`DID NOT RAISE SiteError`），双分支均可区分。
- `t0381_test_f0009`（write-answer 编辑器未出现负分支）：维持已消除。fixture 与断言未回退（`:1035-1044` 含预存评论框节点、断言 `target_not_found` 且零 input）。

reviewer 独立重跑 `tests/unit/test_t0381_domestic_content_sites.py`：53 passed（R6 50 + 本轮新增 3）。危险模式扫描无命中（grep 无 `.skip`/`.only`/`assert True`/`# type: ignore`/注释断言）。

### 本轮新发现

0 条新编号。f0014 的修不彻底残留按原 ID 保留 minor（见上复核，含可复现探针与最小修复方向），不在本轮重复立案。

## 结论

- 前轮 finding 复核：`t0381_test_f0013` 已消除（切片窗 mutant 在交付 fake 下两条长页用例必红，双探针实证）；`t0381_test_f0010` 已消除（pin 配图正/缺双分支、守卫忽略 mutant 必红）；`t0381_test_f0014` 修不彻底、保留 minor（fake 锚定分支正则对真实转义表达式失效，`: false` 字面量 mutant 仍 PASS；生产字面量正确、主门禁已锁，不升格）；`t0381_test_f0009` 维持已消除。
- 改测方向复核：无迁就实现的改测。既有断言未删未弱化；本轮变更为收紧型——fake 切片分支随长页语义改为真截断、新增 3 条用例（selector-miss、pin 配图、抖音 reply 长页；知乎长页为 R6 既有并维持）。唯 anchored-clear fake 分支的正则未对齐真实生产表达式，属新代码自身的保真缺口（记 f0014），不是把旧断言改成迁就实现。
- 本轮新发现：0 条（f0014 按原 ID 继续处置）
- 未进表的提示：fake `slice(0, 500)` 分支仍返回未截断正文（`:223-224`），该表达式仅供 `wait_cloudflare_clear` 风险扫描（`runtime.py:762-766`），不在提交验证路径上且无现行用例依赖其截断区分，不立案；`wait_for` 未知表达式默认 True 的既有 fake 弱点未变，本轮新用例不单独依赖它。
- 总体判断：PASS——R6 唯一 important（f0013）已由真截断 fake + 双长页用例真实锁定（mutant 必红），f0010 残留消除；仅余 f0014 一条 minor（生产行为经检查正确、探针证实现行为无误，缺口仅在 fake 正则对真实表达式的区分力），不阻断，五条 AC 打勾均有可信测试或证据支撑。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站 `domestic_direct` 注册、schema CLI 全等、无 `--profile` 拒斥均有交付测试，53 条重跑全过。
- AC-0002：TICK-VALID，re_verified。`sec_uid` 双测、定时过滤、19 位 ID 保真、upload 草稿/未确认/发布落点齐备；抖音 reply 长页验证现由真截断 fake 下的长页用例锁定（切片窗 mutant 必红）。
- AC-0003：TICK-VALID，re_verified。WBI 字面 golden、精确只读动作集、view handler 权益输出、字幕 `w_rid` 接线复算、`-352`/412 熔断均有真实断言，本轮未回退。
- AC-0004：TICK-VALID，re_verified。19 位 ID、`/feeds`、paging 改写、搜索过滤、40362、Comment v5、写文章草稿/发布、确认门禁齐备；知乎 comment 长页经切片窗 mutant 证伪敏感（R6 的 TICK-VOID 已消除），pin 配图双分支有交付用例（f0010 已消除），selector-miss fake 正则窄口记 minor f0014（生产字面量经检查正确）。
- AC-0005：TICK-VALID，trust_prior。依赖 progress 三站只读实测脱敏记录（`ok:true`、长 ID 字符串、无写操作）；reviewer grep 复核生产代码无环境名硬编码，实机环境本身无法独立复验。

coverage = 4/5

建议合并前人工抽查 trust_prior 项

verdict: PASS

## Round 8 (2026-12-13T20:21:58+08:00)

reviewed_scope: 925e2f14447e9b0f

### 前轮 finding 复核

- `t0381_test_f0014`（selector-miss fake 正则不匹配生产转义表达式）：已消除。fake 锚定分支（`tests/unit/test_t0381_domestic_content_sites.py:191-218`）现以 `json.JSONDecoder().raw_decode` 解码 `querySelector(` 后的 JSON 字符串字面量（:201-205），再从解码后的 selector 提取 placeholder（:206-210）、按快照 attrs 判 hit/miss（:212-215）、未命中时应用表达式自身的 miss 字面量（:216-217），与生产构造对齐（`src/backend/cbrowser/agent_executor/sites/runtime.py:837`、`:841-842` 经两层 `json.dumps` 转义）。reviewer 独立变异探针（运行时 monkeypatch `SiteContext.evaluate` 把 `: true;` 改为 `: false;`，不改文件、其余构造同生产）：baseline `test_zhihu_comment_editor_unmount_selector_miss`（`:1073-1082`）PASS，mutant FAIL（`SiteError: verification_failed`）——实施方自述属实。哨兵直查佐证：`editors_cleared=False` 时 fake 对 hit 两字面量均返回 `False`、miss 字面量 `true` 返回 `True`、`false` 返回 `False`，hit/miss 与字面量双维可区分，非落回属性。独立重跑整文件：53 passed，无回归。任务 AC 打勾经核对仍为全勾（`docs/tasks/t0381_domestic_content_sites_cli/task.md:35-39`），本轮修复为 test 侧 fake 保真、未删未弱化断言，危险模式扫描无命中。

### 本轮新发现

0 条新编号。f0014 已消除，不升格残留。

## 结论

- 前轮 finding 复核：R7 唯一保留的 minor `t0381_test_f0014` 已消除（变异探针实证 `:false` mutant 必红、哨兵直查 hit/miss 双维区分）；R6 的 important f0013 与 f0010 已在 R7 消除，本轮整文件 53 条重跑全过、无回退。
- 改测方向复核：无迁就实现的改测。本轮改动为 fake 分支对齐生产转义表达式（JSON 解码 + 应用表达式自身 miss 字面量），断言（`state == submitted`）未变，效果是收紧：旧 `:false` 字面量 mutant 由绿转红。
- 本轮新发现：0 条
- 未进表的提示：fake miss 建模仅覆盖 placeholder 选择器，id 选择器 miss 仍落回 `editors_cleared` 属性（`tests/unit/test_t0381_domestic_content_sites.py:206-218`）；但生产 id/placeholder 两路共用同一条 miss 字面量（`src/backend/cbrowser/agent_executor/sites/runtime.py:841-842`），placeholder 用例的变异敏感已锁住该字面量，可选补 id 锚定用例，不立案。`wait_for` 未知表达式默认 True 的既有 fake 弱点未变，本轮用例不单独依赖它。
- 总体判断：PASS——f0014 已由 JSON 解码 + 字面量应用的 fake 修复真实锁定（mutant 必红、53 条全过），五条 AC 打勾均有可信测试或证据支撑，无未解决 critical/important/minor。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。三站 `domestic_direct` 注册、schema CLI 全等、无 `--profile` 拒斥均有交付测试，53 条重跑全过。
- AC-0002：TICK-VALID，re_verified。`sec_uid` 双测、定时过滤、19 位 ID 保真、upload 草稿/未确认/发布落点齐备，53 条重跑无回退。
- AC-0003：TICK-VALID，re_verified。WBI 字面 golden、精确只读动作集、view handler 权益输出、字幕 `w_rid` 接线复算、`-352`/412 熔断均有真实断言，本轮未回退。
- AC-0004：TICK-VALID，re_verified。19 位 ID、`paging.next` 改写、`/feeds`、搜索过滤、40362、Comment v5、写文章草稿/发布、确认门禁齐备；selector-miss 子行为现经 `:false` 变异探针证伪敏感（f0014 已消除）。
- AC-0005：TICK-VALID，trust_prior。依赖 progress 三站只读实测脱敏记录（`ok:true`、长 ID 字符串、无写操作）；reviewer grep 复核生产代码无环境名硬编码，实机环境本身无法独立复验。

coverage = 4/5

建议合并前人工抽查 trust_prior 项

verdict: PASS
