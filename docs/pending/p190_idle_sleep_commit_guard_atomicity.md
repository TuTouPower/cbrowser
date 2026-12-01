---
pid: "p190"
slug: "idle_sleep_commit_guard_atomicity"
status: "closed"
resolution: "resolved"
reason: "在 ProfileService.set_desired_state 持有 profile 锁期间增加 post-commit 校验：若 idle_sleep 在 session.commit() await 窗口期间被消费者打断则立即补偿恢复 running/wake，并补确定性回归测试；tests/unit/test_t117_lifecycle_regressions.py 11 passed"
fix_ref: "main"
---
# p190 idle_sleep commit_guard 与最终 commit await 之间的窄窗口

- 现象：`commit_guard` 在仓库事务同步段末尾检查消费者时间戳，随后 `write_transaction` 才 `await session.commit()`；消费者若恰好在该 await 窗口登记，仍可能把 `stopped` 写入。
- 影响：AC-006 的强语义在极窄窗口内退化为 Supervisor 补偿 wake + 扫描防拆；用户体验通常由补偿恢复，但数据库曾短暂记录 stopped。影响 idle_sleep 交接，不影响手动启停。
- 根因：消费者 demand 是内存事件，未与 SQLite 条件更新在同一原子条件中；同步 guard 无法覆盖 commit await。
- 测试缺口：已有慢仓库回归覆盖 guard 前到达；缺 commit await 期间到达的确定性测试。需要 DB 级原子条件（如 generation/demand 版本）或将语义明确为补偿保证。
- 线索：`src/backend/cbrowser/adapters/database/repository.py` 的 `commit_guard`；`tests/unit/test_t117_lifecycle_regressions.py::test_t117_consumer_during_slow_idle_write_prevents_stopped`。
- 处理：main；resolution=resolved；reason=在 ProfileService.set_desired_state 持有 profile 锁期间增加 post-commit 校验：若 idle_sleep 在 session.commit() await 窗口期间被消费者打断则立即补偿恢复 running/wake，并补确定性回归测试；tests/unit/test_t117_lifecycle_regressions.py 11 passed
