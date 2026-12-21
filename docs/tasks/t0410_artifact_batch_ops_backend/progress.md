---
tid: "t0410"
slug: "artifact_batch_ops_backend"
title: "Artifact 批量操作与跨环境文件查询后端契约"
kind: "entry"
created_at: "2026-12-21T08:11:59+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0410_artifact_batch_ops_backend"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "af92b2953f2a98aa52442e32fdcacc1183557aee"
spec_source_sha: "af92b2953f2a98aa52442e32fdcacc1183557aee"
depends_on: ""
conflicts_with: ""
spec: "storage_and_artifacts"
note: "用户 2026-12-21 需求：支持单环境与跨环境批量管理文件（删除、下载、移动到其他环境、复制到其他环境）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-21：新增 `artifact_batch.py`（跨环境查询/批量删除/幂等/SSE）、`artifact_transfer.py`（复制/移动原子 staging、配额、同名 `_1` 递增与目标目录安全校验）、`artifact_zip.py`（单/多环境 ZIP 与唯一条目名）、`asgi_artifact_batch_routes.py`（鉴权、请求校验与流式响应），并在 `asgi_app.py` 接入路由。
- 2026-12-21：批量变更使用持久化 `Idempotency-Key` 记录（`artifact_batch_idempotency.json`），批量锁串行化同名/配额竞争；目标环境交换目录安全校验拒绝符号链接；下载方向复制/移动同步写入目标交换目录并由既有对账去重防重复。
- 2026-12-21：同步 `schemas/openapi/cbrowser_v1.json` 与生成类型 `src/frontend/src/shared/api/generated/cbrowser_v1.d.ts`；更新 `docs/blueprint/artifacts.md` 与 `docs/specs/storage_and_artifacts.md`。
- 2026-12-21 Round 1 修复：拆分 `artifact_batch_common.py`/`artifact_batch.py`/`artifact_transfer.py`/`artifact_zip.py`；修复移动源删除失败的数据安全路径并补写持久化修复与回滚失败日志；补齐 OpenAPI 404/409 与全局响应字段；强化内容/SSE 断言、真实线程并发交错、ASGI 断开清理与边界分支用例。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-21T08:55:40+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0410_code_f0001|important|已修|源删除失败区分源是否仍存在：源已移除则保留目标并尽力修复索引，源完整则回滚目标并返回失败，回滚失败记录日志并返回明确错误|src/backend/cbrowser/next_core/artifact_transfer.py|
|t0410_code_f0002|minor|已修|batch-download 补齐 404/409 OpenAPI 响应，GlobalArtifactResponse 输出严格对齐 schema 字段|schemas/openapi/cbrowser_v1.json, src/backend/cbrowser/next_core/artifact_batch_common.py|
|t0410_test_f0001|important|已修|复制/ZIP 逐条目内容集合严格相等，SSE 帧解析后按环境精确断言归属计数|tests/unit/test_t0410_artifact_batch_ops.py|
|t0410_test_f0002|important|已修|并发移动与删除/对账改用真实线程、Barrier 与可控延迟交错执行|tests/unit/test_t0410_artifact_batch_ops.py|
|t0410_test_f0003|minor|已修|补齐字段、全不存在删除、非配额写失败、移动重命名/写失败、ZIP 不可读/安全化目录、真实调度器配额补登、幂等重放与畸形 JSON 用例|tests/unit/test_t0410_artifact_batch_ops.py|
|t0410_test_f0004|minor|已修|客户端断开清理改走真实 ASGI 路由与鉴权请求路径|tests/unit/test_t0410_artifact_batch_ops.py|

### Round 2 (2026-12-21T09:12:45+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0410_code_f0003|minor|遗留|双故障分支保留目标副本时补报目标标识与 SSE 通知|t0413|
|t0410_test_f0005|minor|遗留|配额补登用例补 finally 关闭状态存储|t0413|
|t0410_test_f0006|minor|遗留|畸形 JSON 400 响应补断言统一错误字段|t0413|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`PYTHONPATH=src/backend:tests/fixtures .../gate_venv/bin/python -m pytest tests/unit/test_t0410_artifact_batch_ops.py tests/unit/test_t0408_artifact_download_filename.py tests/unit/test_t0395_download_watch_and_sleep_guard.py tests/unit/test_t0395_incremental_download_sync.py tests/unit/test_t0395_download_concurrency_and_disconnect.py tests/unit/test_p194_download_auto_sync.py tests/integration/test_next_core_asgi_lifecycle.py tests/integration/test_t0395_download_lifecycle_integration.py tests/integration/test_t120_asgi_persistent_sessions.py -q -n 0` 通过（43 passed）；`uvx ruff check` 通过；`npm --prefix src/frontend run check:api` 与 `npm --prefix src/frontend run test:types` 通过。
- 黑盒：真实 `python3 -m cbrowser.next_core.cli serve --insecure-http` 进程监听独立回环端口；通过真实 HTTP 会话登录后创建两个环境、上传中文/ASCII 文件、模拟浏览器下载文件并等待后台对账、执行跨环境查询、批量复制（含同名自动重命名）、批量移动、批量 ZIP 下载与批量删除（含不存在项）；观测逐项结果、ZIP 条目 `报告_1.md`/`plain.txt`、目标文件集与无临时残留。证据：`.scratch/e2e_t0410/live_result.json`、`.scratch/e2e_t0410/live_server.log`、`.scratch/e2e_t0410/live_run.log`。
- review：Round 1 FAIL（code 1 important + 1 minor；test 2 important + 2 minor），修复后 Round 2 PASS（code + test 全 AC `TICK-VALID`）；余 3 条 minor 遗留至 t0413。
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 交付跨环境 Artifact 查询、批量删除/复制/移动/ZIP 下载后端契约、持久化幂等、并发与配额保护、SSE 通知、OpenAPI/生成类型与长期文档；Round 2 仅余 3 条非阻断 minor，见 t0413。

### 长期文档闭环

- 已更新 `docs/specs/storage_and_artifacts.md` 与 `docs/blueprint/artifacts.md`：跨环境文件查询、批量删除/复制/移动/ZIP 下载、同名重命名、配额、幂等、并发与 SSE 契约。
