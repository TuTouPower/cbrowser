# Task spec

## 背景

- 来源：2026-11-30 最近 10 天 commit 合并审阅（t113）

- 内容：SupervisorCore 从 `CBROWSER_STREAM_ON_DEMAND`、`CBROWSER_IDLE_SLEEP`、`CBROWSER_IDLE_SLEEP_THRESHOLD`、`CBROWSER_STREAM_IDLE_GRACE_SEC`、`CBROWSER_WAKE_TIMEOUT_SEC` 读取运行行为，但 `compose.yaml` 的 supervisor environment 未传递这些变量，正式部署只能改 compose 才能调阈值；t113 契约声明这些默认值可配置。建议把变量加入 compose（含 `.env` 示例/部署文档）并补 deployment contract 测试，确保运维可设置且不破坏默认值。

- 迁移来源：原 p182
