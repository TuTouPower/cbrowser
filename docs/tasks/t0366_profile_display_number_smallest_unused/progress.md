---
tid: "t0366"
slug: "profile_display_number_smallest_unused"
title: "Profile 显示编号改取最小未用号"
kind: "entry"
created_at: "2026-12-09T20:03:49+08:00"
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
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- TDD：`tests/unit/test_display_number_reuse.py` 先红 3 项（删 #2 后新建仍取 4）；修复后 4 项全绿，含检查点重载后仍复用空缺号、显式编号（迁移路径）不被覆盖。
- 实现：`state_store.create_profile` 默认分配改为 `_allocate_display_number()`（现存编号集合外最小正整数）；`next_display_number` 字段与 upsert 高水位更新保留，仅作检查点/迁移兼容，不再参与分配。调用方核查：控制面新建、克隆、Chrome 导入三条默认路径自动生效，迁移管道显式传号不变。
- 2026-12-09T20:04:14+08:00 | finished: draft -> done (delivery_mode=direct; base=6b2551e47955)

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
- 测试：`PYTHONPATH=src/backend .scratch/gate_venv/bin/python -m pytest tests/unit -q -n auto` 821 passed, 34 subtests passed（含新增 `test_display_number_reuse.py` 4 项、t0350 迁移、t0365 分组与 t131 集成回归）
- 黑盒：无（纯状态存储分配逻辑，由检查点重载单测覆盖持久化路径；部署复验在重新部署时以镜像内临时状态库冒烟完成）
- review：无（delivery_mode=direct，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 新建 Profile 默认取最小未用显示编号，已删除编号可被复用；现存实例重新部署后新建环境从 #1 起填空缺号。显式编号的迁移导入路径及检查点高水位字段保持兼容。

### 长期文档闭环

- specs_index: not_applicable: 仅改变编号分配策略，不改变 browser_isolation 规约的隔离/唯一性契约与既有编号语义
