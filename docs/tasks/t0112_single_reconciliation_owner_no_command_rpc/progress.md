---
tid: "t0112"
slug: "single_reconciliation_owner_no_command_rpc"
title: "统一收敛责任：移除命令式生命周期 RPC 与协调器假错误"
kind: "entry"
created_at: "2026-11-28T03:19:06+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0112_single_reconciliation_owner_no_command_rpc"
worktree: ""
review_level: "full"
review_limit: "10"
verify_limit: "5"
diff_anchor: "effb2c8a64293b36f880ad299c6db007fafe5633"
spec_source_sha: "effb2c8a64293b36f880ad299c6db007fafe5633"
depends_on: ""
conflicts_with: ""
spec: "runtime_lifecycle"
note: "来源 p172；双收敛引擎 + 用 RPC HTTP 结果表达启动成败；铁律拒绝调超时常数，破坏性移除命令式路径; budget: review_limit: 5->10; 用户批准：流程失误致 Round 5 AC 未重勾即派审，需追加复审轮次"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 收敛责任：删除 Supervisor 内部启动/停止命令端点；协调器 `_reconcile_running`/`_reconcile_stopped` 改为纯观察，不再发命令 RPC，也不把传输异常写为 `last_coordinator_error`；用户可见错误改由权威失败事件（restart_blocked/failure_count）产生并按 config_version 隔离。
- 意图采纳：Supervisor 恢复协调器对「全新 running 意图、无实例、无失败史」直接执行启动，替代 API 命令 RPC。
- 入口：期望状态与停止入口返回 202，并携带 `X-Cbrowser-Intent-Generation`（state_revision）与 `X-Cbrowser-Operation-Id`；同步导出 OpenAPI 与生成类型。
- 测试：删除围绕已废止命令 RPC 的整文件与用例（stop_paths / error_responses / control_conflicts / control_error_redaction 及若干 coordinator、integration 用例），新增「协调器不发起命令调用」「慢成功无可见错误」「意图入口 202 回执」用例；旧测试的预期调整仅限契约明确从 200 改为 202 的入口。
- 门禁：`scripts/run_gates.sh` exit 0；黑盒必需模式因缺 8 项 E2E 镜像/缓存前置在收集期 fail-closed（exit 77），真实栈顺延本地补验。
- 阻塞（2026-11-28）：full review Round 2 仍 FAIL（code f006-f009、test f006/f007）。核心未决：状态投影缺当前配置版本字段导致冷启动版本修复在生产路径不生效；业务级收敛超时未按 state_revision 代次持久化；预览/关闭重试仍由观察循环触发且无退避过期；无幂等键的操作 id 未持久化。恢复入口：保留本 worktree 与分支 t112_single_reconciliation_owner_no_command_rpc，按复核报告逐条修复后重新 review。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-11-28T06:10:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0112_code_f0001|important|已修|按意图代次计时，业务级收敛超时（默认 300s）写可见错误并在收敛后清除|src/backend/cbrowser/api/runtime_coordinator.py:35|
|t0112_code_f0002|important|已修|控制权关闭重试由控制域服务按 generation 承载，观察 tick 触发且不升级传输异常|src/backend/cbrowser/api/runtime_coordinator.py:1218|
|t0112_code_f0003|important|已修|全新意图采纳使用当前配置版本，失败实例重启仍用绑定版本|src/backend/cbrowser/supervisor/recovery_coordinator.py:552|
|t0112_code_f0004|important|已修|运行契约正文同步单一意图、代次错误与业务级超时|docs/specs/runtime_lifecycle.md:19|
|t0112_code_f0005|minor|已修|OpenAPI 声明 202 响应头并重新导出生成类型；无幂等键时生成默认意图 id|src/backend/cbrowser/api/v1/router.py:1038|
|t0112_test_f0001|important|已修|E2E 断言失联期无可见错误、仅有进行中状态，入口改 202|tests/e2e/test_runtime_coordinator_e2e.py:109|
|t0112_test_f0002|important|已修|冷启动改为正向采纳用例并 await in-flight 任务|tests/unit/test_supervisor_recovery_coordinator.py:209|
|t0112_test_f0003|important|已修|慢成功桩注入真实延迟，断言失败计数为 0 且全程无可见错误|tests/unit/test_api_runtime_coordinator.py:232|
|t0112_test_f0004|minor|已修|删除并入 fixture 的孤立用例体与不再使用的 fixture|tests/integration/test_runtime_coordinator_integration.py:257|
|t0112_test_f0005|important|已修|新增观察 tick 触发控制域关闭重试的测试|tests/unit/test_api_runtime_coordinator.py:259|

### Round 2 (2026-11-28T07:30:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0112_code_f0006|important|已修|冷启动从权威 profile 端点读取当前版本，单测桩同步生产结构|src/backend/cbrowser/supervisor/recovery_coordinator.py:552|
|t0112_code_f0007|important|已修|收敛超时按 state_revision 代次计时、新意图重置并清除旧代次错误，时钟可注入|src/backend/cbrowser/api/runtime_coordinator.py:1250|
|t0112_code_f0008|important|已修|两个附带重试移出收敛循环，由独立投递器按代次/epoch 带退避与过期驱动|src/backend/cbrowser/services/pending_delivery.py:1|
|t0112_code_f0009|minor|已修|无幂等键时生成 id 先写入审计再回传，响应头 schema 对齐字符串|src/backend/cbrowser/api/v1/router.py:1025|
|t0112_test_f0006|important|已修|E2E 入口断言改 202|tests/e2e/test_runtime_coordinator_e2e.py:46|
|t0112_test_f0007|important|已修|新增冻结时钟下的超时可见/新代次清除用例|tests/unit/test_api_runtime_coordinator.py:294|

### Round 3 (2026-11-28T09:00:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0112_code_f0010|important|已修|收敛超时改用仅由期望状态写入递增的 intent_generation（0019 迁移），观测上报不重置|src/backend/cbrowser/adapters/database/models.py:341|
|t0112_code_f0011|important|已修|投递到期/耗尽时清理持久 pending 标志，API 重启按代次重建交付|src/backend/cbrowser/services/pending_delivery.py:100|
|t0112_code_f0012|minor|已修|POST /stop 与 PATCH 统一先生成并持久化操作 id|src/backend/cbrowser/api/v1/router.py:1093|
|t0112_test_f0008|important|已修|全部 AC 已重新打勾后派审|docs/tasks/t0112_single_reconciliation_owner_no_command_rpc/task.md:37|

### Round 4 (2026-11-28T09:40:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0112_code_f0013|minor|已修|已随 Round 4 代码核实，无 important 遗留|—|
|t0112_code_f0014|minor|已修|已随 Round 4 代码核实，无 important 遗留|—|
|t0112_test_f0009|important|已修|旧启停端点用真实 control app（create_control_app + 0600 token）断言 404|tests/integration/test_t112_intent_endpoints.py:66|

### Round 5/6 (2026-11-28T10:10:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0112_test_f0010|important|已修|流程失误撤回的 AC 已重新勾选，Round 6 两轴均 PASS，9/9 TICK-VALID|docs/tasks/t0112_single_reconciliation_owner_no_command_rpc/task.md:37|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run_gates.sh` exit 0；unit 2444 passed、integration 225 passed、frontend 756 passed。
- 黑盒：`CBROWSER_RUN_E2E=1 scripts/run_gates.sh` 缺 8 项 E2E 镜像/缓存前置，收集期 fail-closed（exit 77）；本 task 无 `[deploy]` AC，本地补验待执行。
- review：full 双轴 6 轮（用户批准 review_limit=10）；Round 6 双轴 PASS，9/9 AC `TICK-VALID`，`task.py review-status` overall=PASS。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 单一收敛责任落地：删除命令式 RPC，Supervisor 自主采纳意图；意图代次仅由期望状态写入递增，业务级收敛超时按代次围栏；附带投递由独立退避/过期驱动；启停入口 202 回执。
- 遗留：真实 Docker/Chrome E2E 缺 8 项镜像/缓存前置，本地补验待执行。
- specs_index：`docs/specs/runtime_lifecycle.md` 登记 t112 并同步单一意图、代次错误、失联可见与投递责任；新增 ADR 20261128。

### 长期文档闭环

在 active spec 的 front matter `tasks` 清单中登记当前 tid（`task.py specs list --json`）；无长期 spec 变更时写 `- specs_index: not_applicable: 具体原因`。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。
