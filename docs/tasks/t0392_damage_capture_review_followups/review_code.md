# Task review t0392（reviewer_focus: 代码）

- task：`t0392_damage_capture_review_followups`
- spec：`docs/tasks/t0392_damage_capture_review_followups/task.md`
- diff_anchor：`e98234bd3ce5bb9f3dd8bf2c24c1bd20d8198026`
- target：`git diff e98234bd3ce5bb9f3dd8bf2c24c1bd20d8198026`
- round：1
- reviewed_at：2026-12-14T21:48:35+08:00

reviewed_scope: f8a1f2fc025e679c

## Findings

无。

## 结论

- 本轮新发现：0 条
- 未进表的提示：
    - 文件过大：`src/backend/cbrowser/next_core/guest_daemon.py` 共 2322 行（基线 2300 行，本 task 净增 22 行），已超 800 行阈值且仍在增长；该文件为既有单体，diff 未给出不可拆硬约束，但未见过大直接导致的本轮可观测缺陷，按降级规则只在此列示。
    - 圈复杂度：`_capture_tick`（`src/backend/cbrowser/next_core/guest_daemon.py:1753`）手算近似 CC=12，达 ≥10 提示线、未达 ≥15；抽取后 `_collect_damage_rects`（`src/backend/cbrowser/next_core/guest_daemon.py:1734`）CC≈5，收集段分支已移出 `_capture_tick`。
    - 残余竞态观察（不在本 task 声明的「检查后、置位前」窗口内，不阻断）：`tracker.diff_rgba`/`diff_region_rgba`（`src/backend/cbrowser/next_core/guest_daemon.py:1667`、`:1788`）不在 `_baseline_lock` 内，`_reset_baseline` 的 `tracker.reset()`（`src/backend/cbrowser/next_core/guest_daemon.py:1675`）与在途 diff 仍可交错；此时在途拍可为部分覆盖，靠代次不一致保持 `valid=False`、下一拍全量 diff 补发缺失 tile 收敛（关键帧路径下新订阅者在请求前已入队：`src/backend/cbrowser/next_core/asgi_ws_streams.py:339` 先于 `:362`，guest 处理见 `src/backend/cbrowser/next_core/guest_daemon.py:2158`）。未持锁的 `valid` 读取（`src/backend/cbrowser/next_core/guest_daemon.py:1766`、`:1798`）最坏陈旧一拍，损伤路径从不置 `valid=True`，次拍全量拍收敛。锁临界区均为 O(1)（代次读 `:1722`、检查置位 `:1729`、`damage_available` 为纯属性 `src/backend/cbrowser/next_core/guest_daemon.py:425`、重置三步 `:1674`），持锁期间不做读屏/轮询、与读屏锁无嵌套、无反转序，事件循环调用方（`src/backend/cbrowser/next_core/guest_daemon.py:1906`、`:2165`）至多短暂等待，无死锁路径。
    - 测试轴观察（不阻断代码结论）：新增 handler 用例只断言全覆盖（`tests/unit/test_t0390_damage_capture.py:337`），像素重构相等由既有直调重置用例对同一 tick 路径覆盖（`tests/unit/test_t0390_damage_capture.py:241`）。
- 总体判断：检查-置位与重置同锁原子化真实关闭声明窗口，收集抽取时序等价，handler 关键帧接线完整，无 critical/important。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。guest handler 在已启用时仍执行显式 `_reset_baseline()`（`src/backend/cbrowser/next_core/guest_daemon.py:2158`），清 tracker 并置 `valid=False`（`:1673`），次拍走 `_capture_full_tick` 对空 tracker 全量 diff 发出全覆盖帧（`:1766`），同路径像素相等由 `tests/unit/test_t0390_damage_capture.py:241` 既有用例断言。
- AC-0002：TICK-VALID，re_verified。代次读、检查-置位与重置三步同锁互斥（`src/backend/cbrowser/next_core/guest_daemon.py:1674`、`:1722`、`:1729`），读屏中途注入重置后该拍代次必然不一致故 `valid` 保持 False、次拍全读后才转有效（`tests/unit/test_t0390_damage_capture.py:271`）。
- AC-0003：TICK-VALID，re_verified。`_collect_damage_rects` 保持 poll→Subtract→再 drain 原序（`src/backend/cbrowser/next_core/guest_daemon.py:1742`），tile/run 与区域读逻辑未改（`:1775`），测试文件 diff 为 97 行纯新增、既有断言零删除。

coverage = 3 / 3

verdict: PASS
