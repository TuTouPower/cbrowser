---
tid: "t0355"
slug: "migration_index_schema_validation"
title: "迁移索引条目的未知键与字段类型校验加固"
kind: "bug"
created_at: "2026-12-09T00:31:46+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0355_migration_index_schema_validation"
worktree: ""
review_level: "full"
review_limit: "8"
verify_limit: "5"
diff_anchor: "7add9552b55f5b8762e2cf9f7be0bc2ff2338ae4"
spec_source_sha: "7add9552b55f5b8762e2cf9f7be0bc2ff2338ae4"
depends_on: ""
conflicts_with: ""
spec: "standalone_desktop_app"
note: "budget: review_limit: 5->6; Round 5 后修正遗留 fix_ref 与草稿正文，需额外交付复核; budget: review_limit: 6->7; t0361 移至主仓状态提交导致 review 指纹变化，需最后一轮确认; budget: review_limit: 7->8; 补齐收尾报告结构导致 review 指纹变化，最后一轮确认"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-09T14:24:30+08:00 | promoted: draft -> todo (review_level=full)
- 2026-12-09T15:23:19+08:00 | budget: review_limit: 5->6; Round 5 后修正遗留 fix_ref 与草稿正文，需额外交付复核
- 2026-12-09T15:27:52+08:00 | budget: review_limit: 6->7; t0361 移至主仓状态提交导致 review 指纹变化，需最后一轮确认
- 2026-12-09T15:31:30+08:00 | budget: review_limit: 7->8; 补齐收尾报告结构导致 review 指纹变化，最后一轮确认

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

尚无 review；执行时按轮次登记。

### Round 2 (2026-12-09T15:00:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0355_code_f0001|minor|已修|direction 先校验字符串再判成员，补 list 类型用例|`src/backend/cbrowser/next_core/docker_desktop_staging.py`、`tests/unit/test_t0350_docker_desktop_migration.py`|
|t0355_code_f0002|minor|遗留|sealed/artifacts 校验重复与 `verify_vault_and_artifacts` 复杂度重构|t0361|
|t0355_test_f0001|minor|已修|补桌面数据根未创建与源归档 sha256 不变断言|`tests/unit/test_t0350_docker_desktop_migration.py`|
|t0355_test_f0002|minor|已修|补 bool、负 file_count、非字符串字段与非法 direction 参数|`tests/unit/test_t0350_docker_desktop_migration.py`|
|t0355_test_f0003|minor|遗留|CLI 级畸形索引退出码/稳定原因用例并入 t0361|t0361|

### Round 3 (2026-12-09T15:10:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0355_test_f0003|minor|遗留|CLI 畸形索引退出码/stderr 用例并入 t0361，并在草稿正文登记|t0361|
|t0355_test_f0004|minor|已修|参数表补 `direction="sideways"`、`total_bytes=True`、`size_bytes=True`|`tests/unit/test_t0350_docker_desktop_migration.py`|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`bash scripts/run_gates.sh` 全绿（`contract` 408 passed / 1 skipped；`unit` 790 passed + 34 subtests；serial 1 passed；`integration` 30 passed；`frontend_test` 110 files / 856 passed；`design:lint` 0 error / 0 warning）
- 黑盒：无（本 task 使用归档 fixture；真实迁移由 t0350 覆盖）
- review：`full` 级独立双路评审 Round 7 通过（`review_code.md` 与 `review_test.md` 均 `PASS`，`reviewed_scope: c5b1904a3f6aeace`；AC 复验 3/3）
- AC 判定：见 `task.md` 行内打勾（AC-0001~0003 全部 `TICK-VALID`）

### 结果摘要

- 完成迁移索引未知键与字段类型校验加固；重构与 CLI 覆盖遗留 `t0361`

### 长期文档闭环

- `docs/specs/standalone_desktop_app.md` 已登记 `t0355`；迁移索引校验纳入桌面迁移回归。
