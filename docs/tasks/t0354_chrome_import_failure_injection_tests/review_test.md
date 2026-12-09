# Task review t0354（reviewer_focus: 测试）

- task：`t0354_chrome_import_failure_injection_tests`
- spec：`docs/tasks/t0354_chrome_import_failure_injection_tests/task.md`
- diff_anchor：`2ef74bc035a62946cee610dbd1a4154ea9bfed04`
- target：`git diff 2ef74bc035a62946cee610dbd1a4154ea9bfed04`
- round：1
- reviewed_at：2026-12-09T14:27:32+08:00

reviewed_scope: 8ef0eb493893cfed

## Findings

### t0354_test_f0001 - 两个被点名的旧回滚用例仍非判别性，mutation guard 未证明原断言会失败

- 严重度：critical
- 锚点：违反 AC-0001（以及范围第一条「抑制回滚时用例必须失败」）
- 位置：`tests/unit/test_t0354_chrome_import_failure_injection.py:133`、`:191`；被加固对象 `tests/unit/test_t0177_chrome_import.py:382`、`:536`；打勾处 `docs/tasks/t0354_chrome_import_failure_injection_tests/task.md:29`
- 问题：diff 中两个旧用例（`test_failure_injection_rolls_back_existing_profile`、`test_cancel_during_injection_rolls_back_and_releases_fence`）一字未改，新文件只新增两条独立 mutation guard。guard 把 `_rollback_existing` 置为 no-op 后断言 `Bookmarks` 出现，但旧用例断言的是 sentinel、`Cookies` 不存在、binding、sandbox、fence、workspace——两者不是同一批可观察量，guard 不能证明旧断言会失败。实测（仅用于复验，未留文件）：把 `_rollback_existing` 置 no-op 后按原样重跑两条旧用例的全部断言，两条仍全绿。原因逐项可查：`sentinel.txt` 位于 `_prepare_stage` 的克隆里（`src/backend/cbrowser/next_core/chrome_import.py:493-505`），`target=existing` 时 offline 跳过 `Cookies`（`:529-530`），binding 只在成功路径写（`:663-691`），`FakeInjector` 不创建 sandbox，workspace/fence 在 `finally` 清理（`:305-311`）。因此 AC-0001 的「证明原断言不是恒真」不成立，guard 的 docstring「if rollback is suppressed, the old failure assertions fail」与事实相反。
- 建议：二选一——在两条旧用例内补可观察残留断言（`Default/Bookmarks`、`Default/History`、`Default/Preferences` 不存在，或断言目标目录 `dir_fingerprint` 等于导入前），使其在抑制回滚时真实变红；或删除旧用例，并让保留的 case 同时覆盖正常路径与抑制回滚路径（同一断言集在两个方向上都要有观测）。

### t0354_test_f0002 - AC-0002 的「失败后 workspace/fence 清理」没有任何断言

- 严重度：important
- 锚点：违反 AC-0002 第三分句
- 位置：`tests/unit/test_t0354_chrome_import_failure_injection.py:72-99`（畸形 NDJSON）、`:104-130`（切换失败）
- 问题：两条新失败注入用例只断言 `job.status/error`、`store.profiles/import_bindings` 与 sentinel，没有断言 fence 释放与 workspace 清空。全仓 `is_fenced` 断言只存在于完成路径与取消路径（`tests/unit/test_t0177_chrome_import.py:445`、`:569`），`workspace_root` 只在取消与磁盘预检用例断言（同文件 `:570`、`tests/unit/test_t0177_chrome_import_fencing.py:173`）。若 `finally` 的 fence/workspace 清理回归（例如异常分支提前 return 或 workspace 路径拼错），这两条用例仍然全绿，AC 的第三分句没有测试支撑。
- 建议：两条失败用例各补 `assert not engine.is_fenced(pid)` 与 `assert list(engine.workspace_root.iterdir()) == []`；畸形 NDJSON 用 `new` 目标时 `pid` 取 `job.profile_id`，切换失败用 existing 目标时取传入 profile 的 id。

### t0354_test_f0003 - 切换失败用例的 sentinel 断言恒真，真实 swap 恢复分支未被触达

- 严重度：important
- 锚点：违反 AC-0002「`_swap_into_place` 抛 `OSError` 时原目标 sentinel 不变」
- 位置：`tests/unit/test_t0354_chrome_import_failure_injection.py:119`、`:126`；生产恢复逻辑 `src/backend/cbrowser/next_core/chrome_import.py:554-567`
- 问题：`monkeypatch.setattr(engine, "_swap_into_place", _boom)` 把被测方法整体替换成纯 `raise`，文件系统从未被触碰，`sentinel.read_text() == "before"` 必然成立，无法失败。生产 `_swap_into_place` 真正的失败恢复分支（先把 target 移到 `previous_profile`，`os.replace(stage, target_dir)` 失败时把 `previous` 换回）完全未被执行；该分支若写错（例如失败时不恢复、或先 `rmtree(target)`），本用例仍绿，AC 的 sentinel 保证被视为通过但实际上没有证据。`OSError -> disk_full` 的映射本身有真实覆盖，问题只在 sentinel 分句是假绿。
- 建议：在文件系统边界注入故障，让真实 `_swap_into_place` 运行并在 stage→target 那次 `os.replace` 上抛 `OSError`（如 patch `cbrowser.next_core.chrome_import.os.replace`，按调用序计数只让第二次失败），随后断言 `job.error == disk_full`、sentinel 内容不变、目标目录指纹与导入前一致。

### t0354_test_f0004 - AC-0003 的 host/name/path 读回核对无判别力

- 严重度：important
- 锚点：违反 AC-0003「按 host/name/path 读回核对」
- 位置：`tests/unit/test_t0354_chrome_import_failure_injection.py:43`、`:58`；被测匹配逻辑 `src/backend/cbrowser/next_core/chrome_import_cdp.py:158-173`
- 问题：两条用例只喂了两种输入——`Storage.getCookies` 返回空列表、或返回与目标完全一致的 cookie。缺陷是 `_cookie_present` 的过滤条件从未被区分：实测把 `_cookie_present` 换成 `return bool(result.get("cookies"))`（完全不看 host/name/path）后两条用例仍通过。真实静默拒绝场景恰是「Chrome 存了别的 host/name/path 的 cookie，但没存目标 cookie」，当前用例无法发现匹配逻辑写错（漏校验 `path`、domain 去点方向错、name 比较错等）。
- 建议：补一条用例，令 `Storage.getCookies` 返回 name 相同但 host（或 path）不同的 cookie，断言 `outcome.imported == 0`、`outcome.failed == 1`；保留现有完全匹配用例作为 imported 分支。

## 结论

- 改测方向复核：无。diff 对既有测试只做 responder 能力扩展（`tests/unit/t0177_helpers.py:76-85`、`tests/unit/test_t0177_chrome_import_injector.py:198-207`），没有改动既有断言或预期；新增 `Storage.getCookies` 响应是被测代码读回所需，未反转/弱化任何 expect。
- 本轮新发现：4 条（1 critical + 3 important）。
- 未进表的提示：
    - task 背景提到「写中断、损坏快照」失败注入，契约区未列对应 AC，本报告不按覆盖缺口计；若仍需承接应另立 AC 或 follow-up。
    - `tests/unit/test_t0354_chrome_import_failure_injection.py:184`、`:193` 的 `_existing_request` / `_new_request` 声明为 `async` 但无 await，属测试结构清理（minor）。
    - 现成的判别性参考：`tests/unit/test_t0177_chrome_import_rollback.py:35` 用目标目录指纹 + 残留文件不存在做断言，对 no-op 回滚有判别力，可直接复用到两条旧用例。
- 总体判断：AC-0001 的核心目标（旧用例在抑制回滚时必失败）未达成，AC-0002/AC-0003 各有一处假绿或缺失断言，task 尚不可信。
- 系统性 follow-up：t0177 test f0008 的 `fix_ref=t0354` 未真正闭合，建议沿用该 fix_ref 在 t0354 内修复，不新建 task；f0009 的 malformed NDJSON 部分本轮已补齐。

### AC 复验方式

- AC-0001：TICK-VOID，re_verified。两条旧用例原样未改，抑制 `_rollback_existing` 后重跑其全部断言仍全绿；新增 guard 断言的是另一批可观察量。
- AC-0002：TICK-VOID，re_verified。畸形 NDJSON 与 `disk_full` 映射有真实断言，但「失败后 workspace/fence 清理」无断言，切换失败用例的 sentinel 断言因被测方法被整体替换而恒真。
- AC-0003：TICK-VOID，re_verified。计数分支有覆盖，但把 `_cookie_present` 改为只看 `bool(cookies)` 后两条用例仍通过，host/name/path 核对无判别力。

coverage = 3 / 3

verdict: FAIL

## Round 2 (2026-12-09T14:37:11+08:00)

reviewed_scope: 0ca7e392e6d3cc96

### Findings

#### t0354_test_f0005 - 畸形 NDJSON 失败路径仍未断言 fence/workspace 清理

- 严重度：minor
- 锚点：AC-0002 第三分句「失败后 workspace/fence 清理」的另一失败路径
- 位置：`tests/unit/test_t0354_chrome_import_failure_injection.py:89-118`
- 问题：Round 1 f0002 只修了切换失败用例（`:149-150` 已补 `is_fenced` 与 workspace 断言）；畸形 NDJSON 用例仍只断言 `status/error/profiles/import_bindings`。该路径的 fence 在 `spool_bundle` 之前注册（`src/backend/cbrowser/next_core/chrome_import.py:233`），清理依赖同一 `finally`（`:305-311`），当前无断言证明它被执行。AC 第三分句已由切换失败用例覆盖，故不阻断；但 new-target 失败路径的 fence/workspace 清理仍无观测。
- 建议：在畸形 NDJSON 用例补 `assert not engine.is_fenced(job.profile_id)` 与 `assert list(engine.workspace_root.iterdir()) == []`。

#### t0354_test_f0006 - AC-0003 只验证 host 维度，name/path 匹配仍无负例

- 严重度：minor
- 锚点：AC-0003「按 host/name/path 读回核对」
- 位置：`tests/unit/test_t0354_chrome_import_failure_injection.py:79-84`
- 问题：Round 1 f0004 已补 wrong-host 负例，`return bool(cookies)` 型实现不再能通过；但匹配键是三元组（`src/backend/cbrowser/next_core/chrome_import_cdp.py:152-163`），只给 host 负例时，漏比 `name` 或 `path` 的实现仍全绿。属覆盖扩展，不阻断。
- 建议：再加一条 `Storage.getCookies` 返回 host/name 相同但 `path` 不同的 cookie，断言 `imported == 0`、`failed == 1`。

### 前轮 finding 复核

- f0001：已消除。两条旧用例就地补 Bookmarks 残留断言（`tests/unit/test_t0177_chrome_import.py:414-420`、`:575-581`）；实测把 `_rollback_existing` 置为 no-op 后两条用例均失败，判别性成立。
- f0002：主体已消除（AC 第三分句由切换失败用例 `:149-150` 覆盖），畸形 NDJSON 路径的残留断言缺口降级为新 minor f0005，不重开 blocker。
- f0003：已消除。改为在 `os.replace` 边界注入（`:133-141`），真实 `_swap_into_place` 执行并命中归位分支；实测把恢复分支替换为不恢复后用例因 sentinel 缺失失败，sentinel 断言已有判别力。
- f0004：已消除（残留 name/path 维度记为 f0006 minor）。新增 wrong-host 负例与「每批一次 getCookies」断言（`:60-84`），消除「只看 `bool(cookies)`」的假绿。

### 改测方向复核

无迁就实现。旧失败用例新增的是「导入残留不存在」断言（强化）；取消用例把 bundle 从 local_storage 换成 cookies+bookmarks（`tests/unit/test_t0177_chrome_import.py:556-559`）是为产生可观测 Bookmarks 残留，属强化判别性；`_swap_into_place` 与 Cookie 读回均只在文件系统 / CDP 系统边界注入。

危险模式扫描：无 `.skip`/`.only`、恒真断言、删/反转/注释断言、条件跳过、阈值放大。`# type: ignore[attr-defined]` 3 处（`tests/unit/test_t0354_chrome_import_failure_injection.py:49`、`:63`、`:77`）已调查：仅用于给闭包函数挂 `reads` 计数属性，不掩盖运行时失败，仓库既有测试同类用法，项目无 typecheck 门禁，不记 finding；建议改为把 list 作为参数传入以消除。

### 本轮新发现

2 条（均为 minor）。

### 未进表的提示

- 旧用例残留断言写成「Bookmarks 不存在 或 不含标记」的析取（`tests/unit/test_t0177_chrome_import.py:418-420`、`:578-580`），正常路径下 Bookmarks 必然不存在，建议收紧为 `assert not bookmarks.exists()`，避免空/无关 Bookmarks 文件被放过。
- `_cookie_responder` 用函数属性记录读回次数导致 3 处 `type: ignore`，可改为显式传入 `reads: list[str]`，同时去掉忽略。
- task 背景提到的「写中断、损坏快照」不在契约区 AC 内，本报告不作为覆盖缺口。

### 总体判断

前轮 4 条 blocker 全部消除或降级为 minor，AC 均有真实、可判别测试支撑；仅余 2 条 minor 覆盖扩展，本 task 可放行。

### 系统性 follow-up

无。t0177 test f0008 已由本 task 闭合（两条旧用例实测在抑制回滚时失败）。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。两条旧用例补 Bookmarks 残留断言，实测把 `_rollback_existing` 置 no-op 后均失败；mutation guard 同步证明抑制回滚时写入的 Bookmarks 实际可见。
- AC-0002：TICK-VALID，re_verified。畸形 NDJSON 断言 `invalid_bundle` 且 profile/binding 为空；切换失败改为在 `os.replace` 边界注入，真实执行归位分支，sentinel 不变、fence 释放、workspace 清空均有断言，no-restore mutant 下用例失败。
- AC-0003：TICK-VALID，re_verified。静默拒绝计 `failed`、落盘计 `imported`，wrong-host 负例与「每批一次 getCookies」断言使 `bool(cookies)` 型实现无法通过。

coverage = 3 / 3

verdict: PASS

## Round 3 (2026-12-09T14:49:02+08:00)

reviewed_scope: 51430b1e3c3d9465

### Findings

#### t0354_test_f0007 - 单条 Cookie 的读回次数断言无法区分「每批一次」与「每条一次」

- 严重度：minor
- 锚点：上下文区「风险与回退」的每批一次读回约定（非 AC 行为）
- 位置：`tests/unit/test_t0354_chrome_import_failure_injection.py:69`、`:83`
- 问题：`assert responder.reads == ["getCookies"]` 的输入只有一条 cookie，每批读回与每条读回在该输入下都只产生一次 `Storage.getCookies`，断言无法区分两者。若实现退回逐条读回，这两条用例仍全绿，批次语义（大 Cookie 集合下 CDP 调用量）无回归保护。计数语义本身（`imported`/`failed`）不受影响，故不阻断。
- 建议：用含 2~3 条 cookie 的输入调用 `apply`，断言 `responder.reads == ["getCookies"]`（一次批次读回），同时断言每条都被计数。

### 前轮 finding 复核

- f0005：已消除。畸形 NDJSON 用例补 `assert engine._fences == {}` 与 `assert list(engine.workspace_root.iterdir()) == []`（`tests/unit/test_t0354_chrome_import_failure_injection.py:136-137`），new-target 失败路径的 fence/workspace 清理有了断言。
- f0006：已消除。Cookie 用例新增错误 name（`:92-98`）与错误 path（`:100-105`）负例，二者分别能捕获忽略 name / 忽略 path 的匹配实现，host/name/path 三维均有判别性负例。

### 改测方向复核

无迁就实现。本轮 diff 只在既有新用例上追加断言与负例（`:92-105`、`:136-137`），没有把任何预期改成当前实现输出，也没有删除或反转既有断言。

危险模式扫描：无 `.skip`/`.only`、恒真断言、删/反转/注释断言、条件跳过、阈值放大、`.value =` 替代交互。`# type: ignore[attr-defined]` 仍为 3 处（`:55`、`:69`、`:83`），用途仍是给闭包挂 `reads` 计数属性，不掩盖运行时失败，Round 2 已调查并按仓库既有约定不记 finding；如需清理可改为显式 list 参数。

### 本轮新发现

1 条（minor）。

### 未进表的提示

- 畸形 NDJSON 用例用私有 `engine._fences` 判空（`:136`），可读性上建议改用 `assert not engine.is_fenced(job.profile_id)`，与其它用例一致。
- 两条旧回滚用例的残留断言仍为「Bookmarks 不存在 或 不含标记」的析取（`tests/unit/test_t0177_chrome_import.py:418-420`、`:578-580`）；实测有判别力，但正常路径下 Bookmarks 必然不存在，收紧为 `assert not bookmarks.exists()` 更直白（Round 2 已提示，非阻断）。

### 总体判断

前两轮 blocker 与 minor 均已消除，AC 由真实、可判别的测试支撑；本轮仅 1 条 minor 覆盖扩展，可放行。

### 系统性 follow-up

无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。两条旧用例补 Bookmarks 残留断言，实测把 `_rollback_existing` 置 no-op 后两条用例均失败；mutation guard 断言抑制回滚时导入的 Bookmarks 可见。
- AC-0002：TICK-VALID，re_verified。畸形 NDJSON 断言 `invalid_bundle`、profile/binding 为空、`_fences` 为空、workspace 清空；切换失败在 `os.replace` 边界注入，真实归位分支后 sentinel 不变且 fence/workspace 清理，no-restore mutant 下用例失败。
- AC-0003：TICK-VALID，re_verified。静默拒绝记 `failed`、落盘记 `imported`，错误 host / name / path 三组负例均断言 `imported == 0`、`failed == 1`，`bool(cookies)` 或漏比任一键的实现无法通过。

coverage = 3 / 3

verdict: PASS

## Round 4 (2026-12-09T14:55:03+08:00)

reviewed_scope: 806d0608c6743a8e

### Findings

本轮未发现新的 critical / important / minor finding。

### 前轮 finding 复核

- f0007：已消除。新增 3 条 Cookie 的批量用例（`tests/unit/test_t0354_chrome_import_failure_injection.py:107-124`），断言 `bulk.imported == 3`、`failed == 0` 且 `len(batch.reads) == 1`；若实现退回逐条读回，`getCookies` 调用数将为 3，该断言必失败，批次语义已有判别力。

### 改测方向复核

无迁就实现。本轮 diff 只追加批量用例，未改动既有断言或预期，未删除/反转任何断言。

危险模式扫描：无 `.skip`/`.only`、恒真断言、删/反转/注释断言、条件跳过、阈值放大、`.value =` 替代交互、mock 被测逻辑本身。`# type: ignore[attr-defined]` 仍为 3 处（`:55`、`:69`、`:83`），用途与 Round 2/3 相同（给闭包挂 `reads` 计数属性），不掩盖运行时失败，按仓库既有约定不记 finding。

### 本轮新发现

0 条。

### 未进表的提示

- 畸形 NDJSON 用例仍用私有 `engine._fences` 判空（`:136`），可读性上可用 `assert not engine.is_fenced(job.profile_id)` 替代（非阻断）。
- 两条旧回滚用例的 Bookmarks 残留断言仍为「不存在 或 不含标记」的析取（`tests/unit/test_t0177_chrome_import.py:418-420`、`:578-580`），实测有判别力；如需更严格可改为 `assert not bookmarks.exists()`（非阻断）。
- 新测试文件导入的 `pytest` 未被使用，可清理（非阻断）。

### 总体判断

四轮 finding 全部消除，AC 均由真实、可判别的测试支撑，无遗留 blocker 或 minor，可放行。

### 系统性 follow-up

无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。两条旧用例的 Bookmarks 残留断言在抑制 `_rollback_existing` 时实测失败；mutation guard 断言抑制回滚后导入的 Bookmarks 可见。
- AC-0002：TICK-VALID，re_verified。畸形 NDJSON 断言 `invalid_bundle`、profile/binding 为空、`_fences` 为空、workspace 清空；切换失败在 `os.replace` 边界注入，真实归位后 sentinel 不变、fence/workspace 清理，no-restore mutant 下用例失败。
- AC-0003：TICK-VALID，re_verified。静默拒绝/落盘/错误 host/错误 name/错误 path 五组输入断言计数，3 条 Cookie 批量用例断言整批仅 1 次读回。

coverage = 3 / 3

verdict: PASS

## Round 5 (2026-12-09T15:03:08+08:00)

reviewed_scope: bad1c8ca7202311f

### Findings

本轮未发现新的 critical / important / minor finding。

### 前轮 finding 复核

- f0007：已消除且未被改动。相对 Round 4，`tests/unit/test_t0354_chrome_import_failure_injection.py` 的批量用例（`:107-124`，3 条 Cookie、`len(batch.reads) == 1`）原样保留；本轮 43 项相关测试复跑全绿。

### 相对上一轮的交付增量

- `docs/specs/chrome_data_import.md:4`：`tasks` 追加 `t0354`，仅 spec 登记。
- `docs/tasks/t0354_chrome_import_failure_injection_tests/progress.md`：收尾文本整理，不参与交付内容判定。
- `src/` 与 `tests/` 相对 Round 4 无变化（diff 行数与内容一致），无改测、无新增/删除测试。

### 改测方向复核

无。本轮未改动任何测试断言或预期。

危险模式扫描：本轮增量不含测试代码；对现交付测试文件复扫无 `.skip`/`.only`、恒真断言、删/反转/注释断言、条件跳过、阈值放大。`# type: ignore[attr-defined]` 仍为 3 处（`:55`、`:69`、`:83`），用途一致（闭包 `reads` 计数属性），不掩盖运行时失败，按仓库既有约定不记 finding。

### 本轮新发现

0 条。

### 未进表的提示

- 沿用 Round 4 的非阻断项：畸形 NDJSON 用例用私有 `engine._fences` 判空（`:136`）；旧回滚用例的 Bookmarks 残留断言为析取写法；新测试文件 `pytest` 导入未使用。均为可选清理。

### 总体判断

交付代码与测试相对 Round 4 未变，仅新增 spec 登记与收尾文本；五轮 finding 全部消除，AC 均由真实、可判别的测试支撑，可放行。

### 系统性 follow-up

无。

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。两条旧用例的 Bookmarks 残留断言在抑制 `_rollback_existing` 时实测失败；mutation guard 断言抑制回滚后导入的 Bookmarks 可见。
- AC-0002：TICK-VALID，re_verified。畸形 NDJSON 断言 `invalid_bundle`、profile/binding 为空、`_fences` 为空、workspace 清空；切换失败在 `os.replace` 边界注入，真实归位后 sentinel 不变、fence/workspace 清理，no-restore mutant 下用例失败。
- AC-0003：TICK-VALID，re_verified。静默拒绝/落盘/错误 host/错误 name/错误 path 五组输入断言计数，3 条 Cookie 批量用例断言整批仅 1 次读回。

coverage = 3 / 3

verdict: PASS
