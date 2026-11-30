---
pid: "p187"
slug: "proxy_pending_observation_orphan"
status: "closed"
resolution: "transferred"
reason: "2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending"
fix_ref: "t118"
---
# p187 代理测速 pending 观测在进程崩溃后永久悬挂

- 现象：`src/backend/cbrowser/services/profile_service.py:2353` 在探测前写入 `status="pending"`；自动探测由 `_schedule_probe`/`_probe_safely`（`:2378-2397`）fire-and-forget 执行，没有持久化 job id。进程崩溃/重启后 `resume_pending_probe_jobs` 只恢复 `proxy_probe_jobs` 作业；t105 删除观测 TTL 后，该 pending 行永久被视为当前观测。最小复现写 pending 后取消探测任务并重建 engine/service：重启前后状态均为 pending，无 unfinished job 可恢复。
- 影响：代理行可能永久显示测速中；用户只能手动重测；自动重测链路在重启后静默失效。同类位点：`_record_pending_observation` 的自动探测调用方；有持久化 job 的 `_probe_one_member` 路径可恢复，不在缺口内。
- 根因：产品缺陷 / 异步任务没有持久身份与终态 owner。pending 观测先落库，但自动探测不是可恢复 job，也没有启动清扫或 pending 专用超时；t105 移除所有观测 TTL 后失去最后兜底。
- 测试缺口：现有作业恢复测试只覆盖 job kind；没有测试自动探测 task 在进程重启后 pending 观测的终态。修复后应补：①自动探测崩溃/重启后 pending 收敛为 failed/unknown 或被恢复；②用户手动重测不受旧 pending 阻挡；③有 job 路径的恢复断言不回归。
- 线索：`.scratch/review_10d/proxy_pending_observation_orphan/repro.py`，输出 `.scratch/review_10d/proxy_pending_observation_orphan/result.txt`；关键输出 `after restart + resume_pending_probe_jobs: status=pending`。
- 处理：t118；resolution=transferred；reason=2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending
