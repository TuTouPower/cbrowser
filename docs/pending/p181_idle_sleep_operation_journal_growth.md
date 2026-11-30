---
pid: "p181"
slug: "idle_sleep_operation_journal_growth"
status: "closed"
resolution: "transferred"
reason: "2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending"
fix_ref: "t118"
---
# p181 空闲休眠每代唯一 stop operation 使操作日志文件无界增长

- 来源：2026-11-30 最近 10 天 commit 合并审阅（t112/t113）
- 内容：`SupervisorCore.stop_profile` 为每次 stop 生成 `reconcile_stop:{profile_id}:{runtime_instance_id}`，`OperationJournal.begin/complete` 在 `data_root/control/operations` 为每个唯一 ID 写 JSON 文件；`src/backend/cbrowser/supervisor/operation_journal.py:22-25` 无保留策略。t113 引入按需唤醒后每次休眠/唤醒都会产生新的 runtime instance，长寿部署中文件名持续增长。建议为 idle_sleep/内部收敛 stop 使用稳定代次键（例如 profile + operation kind 的单一槽位）或增加按时间/数量的安全清理，保留用户请求的可重放记录语义。
- 处理：t118；resolution=transferred；reason=2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending
