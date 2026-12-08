# Task spec

## 背景

- 来源：2026-11-30 最近 10 天 commit 合并审阅（t112/t113）

- 内容：`SupervisorCore.stop_profile` 为每次 stop 生成 `reconcile_stop:{profile_id}:{runtime_instance_id}`，`OperationJournal.begin/complete` 在 `data_root/control/operations` 为每个唯一 ID 写 JSON 文件；`src/backend/cbrowser/supervisor/operation_journal.py:22-25` 无保留策略。t113 引入按需唤醒后每次休眠/唤醒都会产生新的 runtime instance，长寿部署中文件名持续增长。建议为 idle_sleep/内部收敛 stop 使用稳定代次键（例如 profile + operation kind 的单一槽位）或增加按时间/数量的安全清理，保留用户请求的可重放记录语义。

- 迁移来源：原 p181
