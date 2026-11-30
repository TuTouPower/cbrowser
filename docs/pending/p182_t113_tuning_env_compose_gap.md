---
pid: "p182"
slug: "t113_tuning_env_compose_gap"
status: "closed"
resolution: "transferred"
reason: "2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending"
fix_ref: "t118"
---
# p182 t113 按需媒体与空闲休眠调优变量未进入 compose 部署契约

- 来源：2026-11-30 最近 10 天 commit 合并审阅（t113）
- 内容：SupervisorCore 从 `CBROWSER_STREAM_ON_DEMAND`、`CBROWSER_IDLE_SLEEP`、`CBROWSER_IDLE_SLEEP_THRESHOLD`、`CBROWSER_STREAM_IDLE_GRACE_SEC`、`CBROWSER_WAKE_TIMEOUT_SEC` 读取运行行为，但 `compose.yaml` 的 supervisor environment 未传递这些变量，正式部署只能改 compose 才能调阈值；t113 契约声明这些默认值可配置。建议把变量加入 compose（含 `.env` 示例/部署文档）并补 deployment contract 测试，确保运维可设置且不破坏默认值。
- 处理：t118；resolution=transferred；reason=2026-11-30 合并审阅后按开发铁律收敛为 t118_runtime_resource_and_contract_hardening 的单一资源/契约根因修复面；不再保留单点 pending
