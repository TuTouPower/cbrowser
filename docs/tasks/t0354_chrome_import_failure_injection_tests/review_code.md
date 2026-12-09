# Task review t0354（reviewer_focus: 代码）

- task：`t0354_chrome_import_failure_injection_tests`
- spec：`docs/tasks/t0354_chrome_import_failure_injection_tests/task.md`
- diff_anchor：`2ef74bc035a62946cee610dbd1a4154ea9bfed04`
- target：`git diff 2ef74bc035a62946cee610dbd1a4154ea9bfed04`
- round：1
- reviewed_at：2026-12-09T14:29:24+08:00

reviewed_scope: 8ef0eb493893cfed

## Findings

### t0354_code_f0001 - 静默拒绝读回按记录全量拉取 Cookie 罐，真实成功路径也永不落回单次调用

- 严重度：minor
- 锚点：AC-0003（读回核对的实现代价）；`chrome_import_cdp.py:144-173`
- 位置：`src/backend/cbrowser/next_core/chrome_import_cdp.py:144`、`:158-173`
- 问题：`_cookie_present` 对每条 Cookie 单独发一次无参 `Storage.getCookies`，返回整罐 Cookie（`result.get("cookies")` 全量遍历）。CDP 的 `Storage.setCookies` 没有返回值，真实 Chrome 每次成功与静默拒绝都回 `{}`（仓库内已有实测记录：`docs/tasks/t0177_chrome_profile_import_binding/review_code.md:370`），因此 `result.get("success") is not True` 分支在真实环境下对**每条** Cookie 都成立。existing 目标导入 N 条 Cookie 时实际是 2N 次 CDP 往返、N 次整罐序列化（随罐大小 M 增长为 O(N×M)），与 spec 风险节写的「回退：读回只在 `success` 缺失时执行，真实成功路径仍单次调用」矛盾——该回退在真实 Chrome 上不存在。
- 建议：每次 `apply` 只在循环结束后读回一次（或按批），把罐内容转成 `(domain, name, path)` 集合后本地比对；同时修正 spec/`docs/blueprint/testing.md` 中关于「成功路径单次调用」的表述为「每次导入一次额外读回」。

### t0354_code_f0002 - 新测试文件重复实现请求构造 helper，且 `async` 包装无 `await`

- 严重度：minor
- 锚点：行为无关，DRY 与测试结构清理；`tests/unit/test_t0354_chrome_import_failure_injection.py:171-188`
- 位置：`tests/unit/test_t0354_chrome_import_failure_injection.py:171`、`:177`；被重复源 `tests/unit/test_t0177_chrome_import.py:101`
- 问题：`_new_request` 与 `tests/unit/test_t0177_chrome_import.py:101` 的既有 helper 等价（后者支持 `**overrides`），`_existing_request` 同样只是 `ImportJobRequest.from_body` 的薄包装；两者都声明为 `async def` 却无任何 `await`，调用处额外 `await`，读起来像异步构造但实际是同步值。本 task 已因新文件需要这些 helper，重复实现会让后续请求默认值调整出现两处分叉。
- 建议：从 `test_t0177_chrome_import` 复用 `_new_request(**overrides)`，`_existing_request` 改为普通同步函数（或删除，直接调用 `ImportJobRequest.from_body`）。

## 结论

- 前轮 finding 复核（Round N≥2 才写）：无（Round 1）。
- 本轮新发现：2 条（均 minor，0 blocking）。
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/next_core/chrome_import.py` 786 行（本 task 净增 5 行，已逼近 800 important 阈值）、`src/backend/cbrowser/next_core/chrome_import_cdp.py` 463 行（净增 29 行，超 400 minor 阈值）。按降级规则仅提示，不阻断；两份文件后续继续堆逻辑前建议拆分（engine 的 swap/rollback 与 cdp 的 cookie 注入各自独立）。
    - 圈复杂度：`_inject_cookies` 约 6、`_cookie_present` 约 4，均未达 10，无需拆分。
    - 范围外/残留风险（非本 diff 引入）：`_swap_into_place` 自身在 `os.replace(stage, target)` 失败时回滚 `previous`，但若回滚那次 `os.replace` 也失败，异常冒泡后 `previous` 变量仍未赋值（`chrome_import.py:256-261` 的 `previous` 只在成功返回后才有值），`_rollback_existing` 不执行，`finally` 的 `rtree(workspace)` 会连带删掉 `previous_profile`，即该双重失败窗口存在既有 profile 数据丢失面。本 task 只把该路径从 `snapshot_inconsistent` 改为 `disk_full`，未增加回滚，属既有缺陷，建议另立 task 收敛（可复用 `_rollback_existing` + 在 workspace 内保留 `previous_profile`）。
    - 读回身份只看 host/name/path（AC-0003 明确要求），因此 existing 目标中「同 host/name/path 但值不同、新值被静默拒绝」仍会计 `imported`；这是 AC 选定的判定口径，不判缺陷，但若后续要覆盖值变更需扩 AC。
    - 既有回滚用例本身在抑制回滚后仍全绿的判别性缺口属测试层，已由 `review_test.md` `t0354_test_f0001` 记录，本报告不重复计。
- 总体判断：代码轴实现正确，三项 AC 的生产代码与新增失败注入路径真实成立；无 blocking，仅两处 minor（读回代价、测试 helper 重复）。task 仍被测试层 finding 阻断。
- 系统性 follow-up：无新建。`t0177_code_f0026`（静默 `{}` 计数虚高）本 diff 已落地读回核对；`t0177` test f0009 的畸形 NDJSON 分支本 diff 已补测试。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。生产回滚链路独立探针复验：正常失败后目标目录恢复为仅 `Default/sentinel.txt`、`Bookmarks` 不存在、workspace 空、fence 已释放；把 `_rollback_existing` 置 no-op 后同一场景 `Default/Bookmarks` 出现且含 `example.test`/`cancel.test`，两条 guard 用例断言的双向观测成立。
- AC-0002：TICK-VALID，re_verified。`chrome_import.py:255-261` 把 `_swap_into_place` 的 `OSError` 映射为 `disk_full`（`test_swap_failure_maps_to_disk_full_and_keeps_target` 实测通过）；畸形第二行经 `spool_bundle`（`chrome_import_bundle.py:470-475`）抛 `invalid_bundle`，`finally`（`chrome_import.py:305-309`）清 workspace、释放 fence，探针测得 `workspace_root` 为空、`is_fenced=False`，失败后无 profile/binding 残留。
- AC-0003：TICK-VALID，re_verified。`chrome_import_cdp.py:144-156` 在 `success` 非 True 时读回，缺失计 `REASON_INJECT_FAILED`、命中计 imported；`_cookie_present` 对齐 name/path 且两侧 `lstrip('.')` 后比较 domain，与 `_cookie_param` 的 host-only（`url`）与域（`domain`）两种写入口径一致，真实 Chrome 成功与静默拒绝同为 `{}` 也能区分。

coverage = 3 / 3

verdict: PASS

## Round 2 (2026-12-09T14:42:06+08:00)

- round：2
- reviewed_scope: 51430b1e3c3d9465

说明：派审指纹为 `0ca7e392e6d3cc96`；复查期间交付内容继续更新（仅 `tests/unit/test_t0354_chrome_import_failure_injection.py` 192 → 215 行，新增 name/path 不匹配用例，`src/` 无变化），本轮结论按更新后的完整 worktree 复验，故绑定 `51430b1e3c3d9465`。

### 前轮 finding 复核（以 diff 与代码为准）

|finding|结论|证据|
|---|---|---|
|t0354_code_f0001|已消除|`chrome_import_cdp.py:124-171` 重写为批量：循环只做 `Storage.setCookies`，把通过的行收进 `rows`，循环结束后单次 `Storage.getCookies` 建 `(domain, name, path)` 集合本地比对。`test_t0354_chrome_import_failure_injection.py:63`、`:77` 断言 `responder.reads == ["getCookies"]`；独立探针（3 条 Cookie、其中 1 条模拟被静默丢弃）测得 `getCookies` 仅 1 次、`imported=2 / failed=1`。spec 风险与回退节已改为「每批 Cookie 只做一次读回」，与实现一致。|
|t0354_code_f0002|已消除|`test_t0354_chrome_import_failure_injection.py:15-21` 直接复用 `test_t0177_chrome_import._new_request`，文件内不再定义 `_existing_request`/`_new_request`；existing 请求改为就地 `ImportJobRequest.from_body`（`:143`、`:179`），`async` 无 `await` 的包装已消失。|

### 本轮新发现

0 条。批量读回改动经逐项核对未引入新缺陷：

- 计数语义不变：`success is False` 与 `_cookie_row` 失败仍在循环内计 failed 且不入 `rows`；批量读回只覆盖已写入候选，命中计 imported、缺失计 `inject_failed`，不存在重复计数或漏计。
- 读回失败处理保守：`Storage.getCookies` 抛 `ImportAbort` 时按 `len(rows)` 计失败并返回，不再逐条重试，既避免 N 次超时放大，也不会把未验证的行计成导入成功。
- 内存与复杂度：`rows` 仅持有待验证的 Cookie 记录，量级同导入条数；无死代码（`_cookie_present` 已删除且无引用）、无未用 import、无吞错路径。

### 未进表的提示

- 文件过大：`src/backend/cbrowser/next_core/chrome_import.py` 786 行（本 task 净增 5 行，逼近 800 important 阈值）、`src/backend/cbrowser/next_core/chrome_import_cdp.py` 461 行（净增 27 行，超 400 minor 阈值）。按降级规则仅提示，不阻断。
- 圈复杂度：`_inject_cookies` 手算约 10~11（循环、两处 `except ImportAbort`、两处集合推导分支），达「结论段提示」档；批量读回让该函数比 Round 1 多一层集合构建，建议后续把「写入 + 读回比对」抽成两个小函数。
- 残留风险（非本 diff 引入，与 Round 1 同）：`_swap_into_place` 若 stage→target 失败且 previous→target 的恢复也失败，`previous` 变量仍未赋值，`_rollback_existing` 不执行，`finally` 清 workspace 会连带删掉 `previous_profile`，属既有 profile 数据丢失窗口；建议另立 task 收敛。
- 读回身份仍只看 host/name/path（AC-0003 规定口径），existing 目标中同身份旧 Cookie 会掩盖同身份新值的静默拒绝；不判缺陷，若要覆盖值变更需扩 AC。
- 测试层观察（归 test 轴，不计入本报告 finding）：`test_t0354_chrome_import_failure_injection.py:49`、`:63`、`:77` 用 `# type: ignore[attr-defined]` 挂 `reads` 属性；name/path 不匹配用例（`:88-105`）已补，host/name/path 三字段均被区分。
- 测试全量复跑：`tests/unit` 780 passed / 34 subtests；`test_t0354_chrome_import_failure_injection.py` + `test_t0177_chrome_import.py` + `test_t0177_chrome_import_injector.py` 27 passed。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。把 `ChromeImportEngine._rollback_existing` 类级置为 no-op 后重跑 `test_failure_injection_rolls_back_existing_profile` 与 `test_cancel_during_injection_rolls_back_and_releases_fence`，两条均因新增的 `Default/Bookmarks` 残留断言变红；不抑制时两条全绿，判别性成立。
- AC-0002：TICK-VALID，re_verified。`test_swap_failure_maps_to_disk_full_and_keeps_target` 改为只让 stage→target 的 `os.replace` 抛错，真实 `_swap_into_place` 的 previous→target 恢复分支被触发，断言 `disk_full`、sentinel 仍为 `before`、`is_fenced=False`、`workspace_root` 为空；畸形 NDJSON 经 `spool_bundle`（`chrome_import_bundle.py:470-475`）抛 `invalid_bundle`，探针确认无 profile/binding 残留。
- AC-0003：TICK-VALID，re_verified。`chrome_import_cdp.py:130-171` 批量读回后按 `(domain, name, path)` 比对；探针实测 3 条中 1 条被静默丢弃时 `imported=2 / failed=1` 且只发 1 次 `getCookies`，`wrong_host` 用例证明匹配不是「罐非空即成功」。

coverage = 3 / 3

verdict: PASS

## Round 3 (2026-12-09T14:49:57+08:00)

- round：3
- reviewed_scope: 51430b1e3c3d9465

### 前轮 finding 复核（以 diff 与代码为准）

|finding|结论|证据|
|---|---|---|
|t0354_code_f0001|已消除（本轮再次确认）|`chrome_import_cdp.py:124-171` 为批量实现：循环仅 `Storage.setCookies`，收进 `rows` 后单次 `Storage.getCookies`，构建 `(domain, name, path)` 集合本地比对；本轮重跑探针（3 条 Cookie、1 条模拟静默丢弃）得 `getCookies` 1 次、`imported=2 / failed=1`。spec 风险与回退节与实现一致。|
|t0354_code_f0002|已消除（本轮再次确认）|`test_t0354_chrome_import_failure_injection.py:15-21` 复用 `test_t0177_chrome_import._new_request`；文件内无重复 `_new_request`/`_existing_request`，existing 请求就地 `ImportJobRequest.from_body`（`:166`、`:202`）。|

Round 2 无新增 code finding，本轮无回退。

### 本轮新发现

0 条。对当前 delivered scope（`51430b1e3c3d9465`）重新逐视角体检，`src/` 与 Round 2 审查内容一致（`chrome_import.py` +5/-1、`chrome_import_cdp.py` +27/-4），测试侧本轮新增 `engine._fences == {}`、workspace 空断言与 name/path 不匹配用例，未触及生产逻辑。

- 规格合规：三条 AC 的实现面均有当前代码支撑，无范围外实现（仅 cookie 读回与 swap 错误映射两处生产改动，均落在 AC-0002/AC-0003）。
- 正确性：批量读回不改变计数分支；`success is False` 与 `_cookie_row` 失败仍在写入循环内计入 failed 且不入 `rows`，读回只对候选行计 imported/failed，无重复或漏计。
- 异常路径：`Storage.getCookies` 抛 `ImportAbort` 时按 `len(rows)` 一次性计失败并返回，保守处理且不做 N 次重试。
- 安全：diff 未引入外部输入拼接、日志泄密或凭证落盘；读回只比较 domain/name/path。
- 契约·Breaking：无公开 API/CLI/配置键变更，`disk_full` 为既有 reason 码。
- 性能：读回从每条一次降为每批一次，`rows` 仅持有待验证记录。
- 健壮性/可观测：错误码沿用既有 reason 集合，无空 catch、无静默吞错。

### 未进表的提示

- 文件过大：`src/backend/cbrowser/next_core/chrome_import.py` 786 行（净增 5 行，逼近 800 important 阈值）、`src/backend/cbrowser/next_core/chrome_import_cdp.py` 461 行（净增 27 行，超 400 minor 阈值）。按降级规则仅提示。
- 圈复杂度：`_inject_cookies` 手算约 10~11（达「结论段提示」档），建议后续把写入与读回比对拆成两个小函数。
- 残留风险（非本 diff 引入）：`_swap_into_place` 若 stage→target 失败且 previous→target 恢复也失败，`previous` 未赋值、`_rollback_existing` 不执行，`finally` 清 workspace 会连带删掉 `previous_profile`；既有 profile 数据丢失窗口，建议另立 task 收敛。
- 读回身份只看 host/name/path（AC-0003 规定口径），existing 目标中同身份旧 Cookie 会掩盖同身份新值的静默拒绝；不判缺陷，需覆盖值变更时扩 AC。
- 测试层观察（归 test 轴，不计入本报告 finding）：`test_t0354_chrome_import_failure_injection.py:55`、`:69`、`:83` 使用 `# type: ignore[attr-defined]` 挂 `reads` 属性；`_cookie_responder` 的 `stored_name`/`stored_path` 未标注类型。
- 本轮复跑：`tests/unit` 780 passed / 34 subtests；`test_t0354_chrome_import_failure_injection.py` + `test_t0177_chrome_import.py` + `test_t0177_chrome_import_injector.py` 27 passed；抑制 `_rollback_existing` 后两条旧回滚用例均红。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。本轮再次把 `ChromeImportEngine._rollback_existing` 类级置 no-op 重跑两条旧用例，`test_failure_injection_rolls_back_existing_profile` 与 `test_cancel_during_injection_rolls_back_and_releases_fence` 均因 `Default/Bookmarks` 残留断言变红，不抑制时全绿。
- AC-0002：TICK-VALID，re_verified。探针复现真实 `_swap_into_place` 序列（target→previous、stage→target 抛 `OSError`、previous→target 恢复），作业返回 `disk_full`、sentinel 仍为 `before`、`is_fenced=False`、workspace 空；畸形 NDJSON 用例另断言 `_fences == {}` 与 workspace 空，`invalid_bundle` 且无 profile/binding。
- AC-0003：TICK-VALID，re_verified。批量读回按 `(domain, name, path)` 比对，探针 3 条中 1 条被丢弃时 `imported=2 / failed=1` 且 `getCookies` 仅 1 次；`wrong_host`/`wrong_name`/`wrong_path` 三类用例证明匹配不是「罐非空即成功」。

coverage = 3 / 3

verdict: PASS

## Round 4 (2026-12-09T14:57:07+08:00)

- round：4
- reviewed_scope: 806d0608c6743a8e

### 前轮 finding 复核（以 diff 与代码为准）

|finding|结论|证据|
|---|---|---|
|t0354_code_f0001|已消除（第三次确认）|`chrome_import_cdp.py:124-171` 仍为批量实现：写入循环只发 `Storage.setCookies`，收进 `rows` 后单次 `Storage.getCookies` 建 `(domain, name, path)` 集合本地比对；本轮探针 3 条 Cookie、1 条静默丢弃得 `getCookies` 1 次、`imported=2 / failed=1`；新增用例 `test_t0354_chrome_import_failure_injection.py:107-121` 断言 3 条批量只读 1 次。|
|t0354_code_f0002|已消除（第三次确认）|`test_t0354_chrome_import_failure_injection.py:15-21` 复用 `test_t0177_chrome_import._new_request`；无重复 helper，existing 请求就地 `ImportJobRequest.from_body`（`:182`、`:218`）。|

Round 3 未新增 code finding，本轮无回退。

### 本轮新发现

0 条。对比 Round 3，`src/` 无改动（`chrome_import.py` +5/-1、`chrome_import_cdp.py` +27/-4 与上轮一致），交付差异仅在测试文件新增批量单次读回断言（215 → 231 行）。按维度复查：

- 规格合规：三条 AC 的实现面仍由当前代码支撑；无范围外改动，生产改动仍只有 swap `OSError → disk_full` 映射与 Cookie 批量读回。
- 正确性：写入循环的失败分支（`RecordError`、`ImportAbort`、`success is False`）不入 `rows`，读回阶段只对候选行判 imported/failed，无重复计数或漏计；`_cookie_row` 默认 `path="/"` 与读回键一致。
- 异常路径：读回抛 `ImportAbort` 时按 `len(rows)` 一次性计失败并返回，不做 N 次重试，且不会把未验证行计为成功。
- 安全：无外部输入拼接/执行，读回仅比较 domain/name/path，无凭证或 Cookie 值落日志。
- 契约·Breaking：无公开签名、CLI、配置键或 schema 变更；`disk_full`、`inject_failed` 均为既有 reason 码。
- 性能：读回为每批一次，`rows` 仅持有待验证记录，无循环内全罐拉取。
- 架构/可维护性：`_inject_cookies` 职责单一，无死代码、无未用 import（`_cookie_present` 已删除且无引用）。
- 健壮性/可观测：错误码沿用既有集合，无空 catch 或静默吞错。

### 未进表的提示

- 文件过大：`src/backend/cbrowser/next_core/chrome_import.py` 786 行（净增 5 行，逼近 800 important 阈值）、`src/backend/cbrowser/next_core/chrome_import_cdp.py` 461 行（净增 27 行，超 400 minor 阈值）、`tests/unit/test_t0354_chrome_import_failure_injection.py` 231 行（新建，未达 600 测试阈值）。按降级规则仅提示。
- 圈复杂度：`_inject_cookies` 手算约 10~11，达「结论段提示」档；建议后续把写入与读回比对拆成两个小函数。
- 残留风险（非本 diff 引入）：`_swap_into_place` 若 stage→target 失败且 previous→target 恢复也失败，`previous` 未赋值、`_rollback_existing` 不执行，`finally` 清 workspace 会连带删掉 `previous_profile`；既有 profile 数据丢失窗口，建议另立 task 收敛。
- 读回身份只看 host/name/path（AC-0003 规定口径），existing 目标中同身份旧 Cookie 会掩盖同身份新值的静默拒绝；不判缺陷，需覆盖值变更时扩 AC。
- 测试层观察（归 test 轴，不计入本报告 finding）：`test_t0354_chrome_import_failure_injection.py:55`、`:69`、`:83` 仍用 `# type: ignore[attr-defined]` 挂 `reads` 属性；`_cookie_responder` 的 `stored_name`/`stored_path` 未标注类型。
- 本轮复跑：`tests/unit` 780 passed / 34 subtests；目标三个测试文件 27 passed；抑制 `_rollback_existing` 后两条旧回滚用例均红；swap 探针复现 target→previous、stage→target 抛错、previous→target 恢复，结果为 `disk_full`、sentinel 不变、fence 释放、workspace 空。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。类级把 `_rollback_existing` 置 no-op 后重跑 `test_failure_injection_rolls_back_existing_profile` 与 `test_cancel_during_injection_rolls_back_and_releases_fence`，两条均因 `Default/Bookmarks` 残留断言变红，不抑制时全绿。
- AC-0002：TICK-VALID，re_verified。swap 探针确认真实 `_swap_into_place` 的恢复分支执行（target→previous、stage→target 抛 `OSError`、previous→target），作业返回 `disk_full`、sentinel 仍为 `before`、`is_fenced=False`、workspace 空；畸形 NDJSON 用例断言 `_fences == {}`、workspace 空、无 profile/binding，`invalid_bundle`。
- AC-0003：TICK-VALID，re_verified。批量读回按 `(domain, name, path)` 比对，探针 3 条中 1 条被丢弃时 `imported=2 / failed=1` 且 `getCookies` 仅 1 次；`wrong_host`/`wrong_name`/`wrong_path` 与批量单读断言共同证明匹配与计数不是「罐非空即成功」。

coverage = 3 / 3

verdict: PASS

## Round 5 (2026-12-09T15:06:26+08:00)

- round：5
- reviewed_scope: bad1c8ca7202311f

### 前轮 finding 复核（以 diff 与代码为准）

|finding|结论|证据|
|---|---|---|
|t0354_code_f0001|已消除（第四次确认）|`chrome_import_cdp.py:124-171` 批量实现未变：写入循环只发 `Storage.setCookies`，收进 `rows` 后单次 `Storage.getCookies` 建 `(domain, name, path)` 集合本地比对；本轮重跑探针 3 条 Cookie、1 条静默丢弃得 `getCookies` 1 次、`imported=2 / failed=1`。|
|t0354_code_f0002|已消除（第四次确认）|`test_t0354_chrome_import_failure_injection.py:15-21` 复用 `test_t0177_chrome_import._new_request`；文件内无重复 helper，existing 请求就地 `ImportJobRequest.from_body`。|

Round 4 未新增 code finding，本轮无回退。

### 本轮新发现

0 条。相对 Round 4（`806d0608c6743a8e`）唯一非流程改动是 `docs/specs/chrome_data_import.md` front matter 的 `tasks: [t0177, t0352, t0353]` → `[t0177, t0352, t0353, t0354]`（+1/-1）；`src/` 与 `tests/` 的 diff 统计与上轮完全一致（`chrome_import.py` +5/-1、`chrome_import_cdp.py` +27/-4、`tests/` 四处 responder/断言扩展 + 新建 231 行测试文件），`progress.md` 收尾文本属流程文件、不入指纹。按维度复查：

- 规格合规：登记 t0354 到关联 spec 的任务列表与实现一致，未引入新行为；三条 AC 的实现面仍由当前代码支撑，无范围外实现。
- 正确性：`_inject_cookies` 写入失败分支（`RecordError`、`ImportAbort`、`success is False`）不入 `rows`，读回只对候选行判 imported/failed；探针复核计数无重复或漏计。
- 异常路径：读回抛 `ImportAbort` 按 `len(rows)` 一次性计失败返回，不做逐条重试；swap 探针确认恢复分支执行、`disk_full` 映射、sentinel 不变、fence 释放、workspace 空。
- 安全：无外部输入拼接/执行，无凭证或 Cookie 值落日志，读回仅比较 domain/name/path。
- 契约·Breaking：无公开签名、CLI、配置键或 schema 变更；spec 任务列表变更不构成行为契约变化，`contract` 门禁 408 passed / 1 skipped。
- 性能：读回每批一次，`rows` 只持有待验证记录。
- 架构/可维护性：无死代码、无未用 import、无 `_cookie_present` 残留引用。
- 健壮性/可观测：错误码沿用既有 reason 集合，无空 catch、无静默吞错。

### 未进表的提示

- 文件过大：`src/backend/cbrowser/next_core/chrome_import.py` 786 行（净增 5 行，逼近 800 important 阈值）、`src/backend/cbrowser/next_core/chrome_import_cdp.py` 461 行（净增 27 行，超 400 minor 阈值）、`tests/unit/test_t0354_chrome_import_failure_injection.py` 231 行（新建，未达 600 测试阈值）。按降级规则仅提示。
- 圈复杂度：`_inject_cookies` 手算约 10~11，属「结论段提示」档，建议后续把写入与读回比对拆成两个小函数。
- 残留风险（非本 diff 引入）：`_swap_into_place` 若 stage→target 失败且 previous→target 恢复也失败，`previous` 未赋值、`_rollback_existing` 不执行，`finally` 清 workspace 会连带删掉 `previous_profile`；既有 profile 数据丢失窗口，建议另立 task 收敛。
- 读回身份只看 host/name/path（AC-0003 规定口径），existing 目标中同身份旧 Cookie 会掩盖同身份新值的静默拒绝；不判缺陷，需覆盖值变更时扩 AC。
- 测试层观察（归 test 轴，不计入本报告 finding）：`test_t0354_chrome_import_failure_injection.py:55`、`:69`、`:83` 仍用 `# type: ignore[attr-defined]` 挂 `reads` 属性；`_cookie_responder` 的 `stored_name`/`stored_path` 未标注类型。
- 本轮复跑：`tests/unit` 780 passed / 34 subtests；`.repo_template/tests -m contract` 408 passed / 1 skipped；目标三个测试文件 27 passed；抑制 `_rollback_existing` 后两条旧回滚用例均红。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。类级把 `_rollback_existing` 置 no-op 后重跑两条旧回滚用例，均因 `Default/Bookmarks` 残留断言变红；不抑制时全绿，判别性成立。
- AC-0002：TICK-VALID，re_verified。swap 探针复现 target→previous、stage→target 抛 `OSError`、previous→target 恢复，作业返回 `disk_full`、sentinel 仍为 `before`、`is_fenced=False`、workspace 空；畸形 NDJSON 用例断言 `_fences == {}`、workspace 空、无 profile/binding，`invalid_bundle`。
- AC-0003：TICK-VALID，re_verified。批量读回按 `(domain, name, path)` 比对，探针 3 条中 1 条被丢弃时 `imported=2 / failed=1` 且 `getCookies` 仅 1 次；`wrong_host`/`wrong_name`/`wrong_path` 与批量单读断言共同证明匹配与计数不是「罐非空即成功」。

coverage = 3 / 3

verdict: PASS
