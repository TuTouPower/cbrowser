---
tid: "t0374"
slug: "fix_motion_primitives_default_port_literal"
title: "修复 MotionPrimitives 单测含默认端口 56661 字面量破坏 test_t054 门禁"
kind: "bug"
created_at: "2026-12-12T22:16:51+08:00"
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

- 复现：`tests/unit/test_t054_no_default_port_literal.py` 报告 `assert 4 == 1`，命中 `src/frontend/src/shared/ui/MotionPrimitives.test.tsx` 第 92、99、111 行 `"ws://127.0.0.1:56661/cdp"`。
- 修复：将上述 3 处单测示例端口字面量替换为非保留测试端口 `19443`。
- 验证：`test_t054_no_default_port_literal.py` 1/1 通过（0.17s），`npm --prefix src/frontend run test:types` 与 `npx vitest run src/shared/ui/MotionPrimitives.test.tsx` 1 文件 / 5 用例全部通过。
- 2026-12-12T22:18:10+08:00 | finished: draft -> done (delivery_mode=direct; base=fd795724ce42)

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
- 测试：`pytest -q tests/unit/test_t054_no_default_port_literal.py` 1 passed (0.17s)；`npm --prefix src/frontend run test:types` exit 0；`npx vitest run src/shared/ui/MotionPrimitives.test.tsx` 1 file / 5 tests passed (7.51s)
- 黑盒：无（仅修复单测示例端口字面量，未改生产运行时行为）
- review：无（`delivery_mode=direct`，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 将 `src/frontend/src/shared/ui/MotionPrimitives.test.tsx` 中 `CopyHarness` 复制测试用的硬编码端口 `56661` 替换为 `19443`，消除与 `t054` 单一默认端口字面量守卫的冲突。

### 长期文档闭环

- specs_index: not_applicable: 仅调整单测示例字符串端口，未变更任何长期产品或接口规格契约。
