---
tid: "t0361"
slug: "migration_index_validation_split"
title: "拆分迁移索引校验并降低 verify_vault_and_artifacts 复杂度"
kind: "bug"
created_at: "2026-12-09T15:23:12+08:00"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0361_migration_index_validation_split"
worktree: ""
review_level: "full"
review_limit: "5"
verify_limit: "5"
diff_anchor: "58fd4ec18785f6ec8cb1c6ab1e71f1db2742f6ff"
spec_source_sha: "58fd4ec18785f6ec8cb1c6ab1e71f1db2742f6ff"
depends_on: ""
conflicts_with: ""
spec: "standalone_desktop_app"
note: "t0355 code f0002 / test f0003 遗留：sealed+artifacts 校验重复、CC 过高、CLI 畸形索引用例"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 2026-12-09T15:46:31+08:00 | promoted: draft -> todo (review_level=full)

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 follow-up tid（`tNNNN`）；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。每轮写一张独立表；同一 finding 可在后续轮的表里再次记账（以最后一轮状态为准），但同一张表内同一 finding 只写一行。

### Round 1 (2026-12-09T15:55:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0361_test_f0001|minor|已修|CLI 用例扩为 sealed 未知键、sealed 类型错误、artifacts 未知键三态，断言退出码/stderr/目标未创建|`tests/integration/test_t0350_docker_migration_e2e.py`|

### Round 2 (2026-12-09T16:00:00+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0361_test_f0002|minor|已修|CLI 用例补 `artifacts_index.json` `size_bytes` 类型错误组合|`tests/integration/test_t0350_docker_migration_e2e.py`|

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足 / 未满足
- 测试：`bash scripts/run_gates.sh` 全绿（`contract` 408 passed / 1 skipped；`unit` 795 passed + 34 subtests；serial 1 passed；`integration` 31 passed；`frontend_test` 110 files / 856 passed；`design:lint` 0 error / 0 warning）
- 黑盒：无（CLI 归档 fixture 验收；真实迁移由 t0350 覆盖）
- review：Round 2 代码/测试均 PASS；新增 1 条 minor 已修，Round 3 待审
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成索引校验 helper 拆分与 CLI 畸形索引用例；无遗留

### 长期文档闭环

涉及长期需求规格时，在 front matter `spec` 字段填写对应 active spec 的 `<slug>`（多个以逗号分隔，见 `task.py specs --json`）并按需更新对应 spec 正文；不触及长期规格的修复或重构留空 `spec: ""` 即可。正式 spike 须有 report、现存 finding、采纳结论、后续 tid 或无需后续理由；finish 会检查这些引用。

- `docs/specs/standalone_desktop_app.md` 已登记 `t0361`；CLI 畸形索引校验纳入桌面迁移回归。
