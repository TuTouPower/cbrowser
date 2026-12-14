---
tid: "t0263"
slug: "verify_t080_storage_semantics_on_real_stack_locally"
title: "本地补验：真实部署上验证 t080 重启持久性、迁移身份一致性与新存储业务语义（AC-003/005/007/008）"
kind: "entry"
created_at: "2026-11-18T10:02:45+08:00"
created_at_source: "git-backfill"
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
note: "本地隔离真实部署（release 20261118212912-a0fed8e）补验 AC-003/005/007/008 全通过（compose 重建持久化与离线终态重放、clone/reset/delete/restore-point、迁移一致性与幂等性、371 个字体挂载校验与缺失集 422 拒绝），并修复 normal_exit 后立即启动 409/UDS 轮询竞态（原 fix_ref: main）"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 处理：main；resolution=resolved；reason=本地隔离真实部署（release 20261118212912-a0fed8e）补验 AC-003/005/007/008 全通过（compose 重建持久化与离线终态重放、clone/reset/delete/restore-point、迁移一致性与幂等性、371 个字体挂载校验与缺失集 422 拒绝），并修复 normal_exit 后立即启动 409/UDS 轮询竞态
- 迁移来源：原 p129

## Review 处置

无

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：本地隔离真实部署（release 20261118212912-a0fed8e）补验 AC-003/005/007/008 全通过（compose 重建持久化与离线终态重放、clone/reset/delete/restore-point、迁移一致性与幂等性、371 个字体挂载校验与缺失集 422 拒绝），并修复 normal_exit 后立即启动 409/UDS 轮询竞态（历史 pending resolved 迁移）
- 黑盒：历史直修迁移，无独立黑盒重跑
- review：无（delivery_mode=direct，历史 pending resolved 迁移）
- AC 判定：草稿直修不适用

### 结果摘要

- 原 pending `p129` 已闭环（resolved）：本地隔离真实部署（release 20261118212912-a0fed8e）补验 AC-003/005/007/008 全通过（compose 重建持久化与离线终态重放、clone/reset/delete/restore-point、迁移一致性与幂等性、371 个字体挂载校验与缺失集 422 拒绝），并修复 normal_exit 后立即启动 409/UDS 轮询竞态（原 fix_ref: main）

### 长期文档闭环

- specs_index: not_applicable: 历史 pending p129 迁移
