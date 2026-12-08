# Task review t115（reviewer_focus: 通用）

- task：`t115_idle_sleep_stop_error_residue_fix`
- spec：`docs/tasks/t115_idle_sleep_stop_error_residue_fix/task.md`
- diff_anchor：`a2635a9c7fdc9d67740c77f5f7815158d9b508b1`
- round：5
- reviewed_at：2026-11-29T15:48:27+08:00

## Round 5

reviewed_scope: deda0163000750b6

本轮基于最终 diff（22 files，+594/-423）重审：相对 Round 4 无新增代码、测试、schema 或文档行为改动，仅维持 AC-0006 的非 `[deploy]` HTTP 黑盒契约与 progress.md 同步。前轮 finding 全部闭环：f001（同代际重复 running 清空错误）改为每次意图写入递增 `intent_generation`、删除显式清空；f002（停止后迟到 error 上报重现错误）改为 error 上报与读取均要求 running 意图；f003 spec 正文已登记意图代际绑定；f004 补齐 AC-0004 重试失效测试并修 t112 恒真断言；f005 陈旧注释（含 Round 2 残留的 `router.py:392-395`）全部修正，全仓无 `lives in coordinator memory` 残留。AC-0006 黑盒 5 步均有可观察证据，本轮独立复跑 `verify.py`（临时目录 root）复现同样 5 阶段输出与 `BLACKBOX PASS`，非假绿。无新问题。

- AC-0001：TICK-VALID，re_verified。`tests/integration/test_t115_intent_bound_error.py:50-56,121-129,160-166`；`src/backend/cbrowser/api/runtime_coordinator.py:369`；`.scratch/t115_blackbox/result.log:33`。
- AC-0002：TICK-VALID，re_verified。`tests/unit/test_t115_intent_bound_runtime_error.py:51-94`；`tests/integration/test_t115_intent_bound_error.py:40-69`；`.scratch/t115_blackbox/result.log:32,35`。
- AC-0003：TICK-VALID，re_verified。`src/backend/cbrowser/adapters/database/repository.py:1377-1383`；`tests/integration/test_t115_intent_bound_error.py:68-89`。
- AC-0004：TICK-VALID，re_verified。`tests/integration/test_t115_intent_bound_error.py:131-143`；`.scratch/t115_blackbox/result.log:34`。
- AC-0005：TICK-VALID，re_verified。`src/backend/cbrowser/domain/models.py:421-425`；`src/backend/cbrowser/adapters/database/repository.py:1630-1634`；`src/backend/migrations/versions/0021_runtime_intent_bound_error.py:30-36`；`tests/integration/test_t115_intent_bound_error.py:150-156`；后端全量 2834 passed / 31 skipped。
- AC-0006：TICK-VALID，re_verified。`task.md:38`（非 `[deploy]` 契约、已打勾）；`.scratch/t115_blackbox/verify.py:66-100` 五步断言；`.scratch/t115_blackbox/result.log:32-37` 五阶段输出 `after error observation` → `after stop intent` → `after retry` → `after second failure` → `after success` 及 `BLACKBOX PASS`；本轮独立复跑 PASS。

## Findings

零 finding。

## AC 复验方式

- AC-0001：TICK-VALID，re_verified。`tests/integration/test_t115_intent_bound_error.py:50-56,121-129,160-166`；`src/backend/cbrowser/api/runtime_coordinator.py:369`；`.scratch/t115_blackbox/result.log:33`。
- AC-0002：TICK-VALID，re_verified。`tests/unit/test_t115_intent_bound_runtime_error.py:51-94`；`tests/integration/test_t115_intent_bound_error.py:40-69`；`.scratch/t115_blackbox/result.log:32,35`。
- AC-0003：TICK-VALID，re_verified。`src/backend/cbrowser/adapters/database/repository.py:1377-1383`；`tests/integration/test_t115_intent_bound_error.py:68-89`。
- AC-0004：TICK-VALID，re_verified。`tests/integration/test_t115_intent_bound_error.py:131-143`；`.scratch/t115_blackbox/result.log:34`。
- AC-0005：TICK-VALID，re_verified。`src/backend/cbrowser/domain/models.py:421-425`；`src/backend/cbrowser/adapters/database/repository.py:1630-1634`；`src/backend/migrations/versions/0021_runtime_intent_bound_error.py:30-36`；`tests/integration/test_t115_intent_bound_error.py:150-156`；后端全量 2834 passed / 31 skipped。
- AC-0006：TICK-VALID，re_verified。`task.md:38`（非 `[deploy]` 契约、已打勾）；`.scratch/t115_blackbox/verify.py:66-100` 五步断言；`.scratch/t115_blackbox/result.log:32-37` 五阶段输出 `after error observation` → `after stop intent` → `after retry` → `after second failure` → `after success` 及 `BLACKBOX PASS`；本轮独立复跑 PASS。

coverage = re_verified / 6

## 结论

verdict: PASS
