# Task spec

## 背景

- 来源：t0410 Round 2 review minor `t0410_code_f0003`、`t0410_test_f0005`、`t0410_test_f0006`。
- 内容：批量移动在源删除失败且目标回滚失败的双故障分支保留目标副本时，失败结果补报 `target_artifact_id` 并向目标环境推送 `artifacts_changed`（幂等重放仍抑制重复事件）；配额补登测试在 `finally` 中关闭状态存储；畸形 JSON 400 响应补断言统一 `ErrorResponse` 的 `message`/`retryable` 字段。
