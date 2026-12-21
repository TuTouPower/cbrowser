---
tid: "t0413"
slug: "artifact_batch_round2_minor_followups"
title: "补齐 Artifact 批量操作异常分支可观测性与测试收尾"
kind: "entry"
created_at: "2026-12-21T09:14:19+08:00"
status: "done"
delivery_mode: "direct"
resolution: ""
branch: ""
worktree: ""
review_level: ""
review_limit: "5"
verify_limit: "5"
diff_anchor: ""
spec_source_sha: ""
depends_on: ""
conflicts_with: ""
spec: ""
note: "来源 t0410 Round 2 review minor：t0410_code_f0003、t0410_test_f0005、t0410_test_f0006"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-21：批量移动源删除失败且目标回滚失败时，失败项补报 `target_artifact_id`/`target_name` 并将目标环境计入受影响 SSE；配额补登用例包 `try/finally` 关闭状态存储；畸形 JSON 400 响应补断言统一 `ErrorResponse` 字段；新增对应回归与幂等重放 SSE 抑制断言。
- 2026-12-21T09:55:43+08:00 | finished: draft -> done (delivery_mode=direct; base=d0c845a1638a)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round N (YYYY-MM-DDThh:mm:ss+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0000_code_f0000|critical/important/minor|已修/遗留/撤回|一句话|文件:行 / tNNNN|

无 finding 时写“Round N 零 finding”。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`PYTHONPATH=src/backend:tests/fixtures .../gate_venv/bin/python -m pytest tests/unit/test_t0410_artifact_batch_ops.py -q -n 0` 通过（12 passed）；`uvx ruff check src/backend/cbrowser/next_core/artifact_transfer.py src/backend/cbrowser/next_core/artifact_batch_common.py tests/unit/test_t0410_artifact_batch_ops.py` 通过；`md_format.py --changed` 无改动，`git diff --check` 通过。
- 黑盒：真实 uvicorn 服务进程（`create_asgi_app`）与 HTTP 会话；注入源/目标删除失败触发批量移动双故障分支，观测失败项返回保留的 `target_artifact_id` 与 `target_name`、目标环境收到一次 `artifacts_changed` SSE、同幂等键重放响应一致且不重复推送。证据：`.scratch/e2e_t0413/live_check.log`、`.scratch/e2e_t0413/live_result.json`、`.scratch/e2e_t0413/targeted_tests.log`。
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 补齐双故障分支目标副本标识与 SSE 可观测性、幂等重放抑制断言、配额补登测试存储清理与畸形 JSON 统一错误字段断言。

### 长期文档闭环

- 无。
