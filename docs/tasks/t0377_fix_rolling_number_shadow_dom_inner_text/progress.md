---
tid: "t0377"
slug: "fix_rolling_number_shadow_dom_inner_text"
title: "修复 RollingNumber 在真实浏览器渲染 Shadow DOM 导致诊断面板 innerText 为空及 test_p192 失败"
kind: "bug"
created_at: "2026-12-12T22:32:16+08:00"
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
spec: "ui_design_system"
note: ""
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 在 `src/frontend/src/shared/ui/MotionPrimitives.test.tsx` 新增 `t0377` 真浏览器模式用例如期捕获 `<number-flow-react>` 缺 `.sr-only` / `aria-hidden`（TDD 红阶段失败）。
- 在 `src/frontend/src/shared/ui/MotionPrimitives.tsx` 将 `RollingNumber` 环境检测改为运行时 `canUseNumberFlow()`，并在真浏览器分支外包 `<span className="relative inline-block tabular-nums">` + `<span className="sr-only">{formattedText}</span>`，对 `<NumberFlow>` 传 `aria-hidden="true"`；符合 `docs/blueprint/conventions.md` 的 `.sr-only` 直接父元素 `relative` 包含块规范。
- 2026-12-13T03:01:16+08:00 | finished: draft -> done (delivery_mode=direct; base=84d6b4884a31)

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
- 测试：`scripts/run_gates.sh` 证据模式（`.scratch/t0377_gate_evidence/manifest.json`，`all_passed: true`）：`protocol_drift_check`、`requirements_check`、`design_lint`、`design_check`、`frontend_build` 均 exit 0；`contract`（416 passed, 1 skipped / 417 cases）、`unit`（412 passed, 34 subtests passed + 1 serial / 413 cases）、`integration`（22 passed / 22 cases）、`frontend_test`（106 files, 842/842 cases）全部通过。
- 黑盒：`env PYTHONPATH=src/backend:tests/fixtures .scratch/gate_venv/bin/python -m pytest -q tests/e2e/test_p192_real_browser_ui_e2e.py` 真实 Chromium 端到端实测通过（1 passed in 3.51s，诊断面板 `[data-testid="sess-diag-frames-decoded"].inner_text()` 正确读取帧数）。
- review：无（`delivery_mode=direct`，跳过独立审阅）
- AC 判定：草稿直修不适用

### 结果摘要

- 修复 `RollingNumber` 在真实浏览器下仅于 Shadow DOM 渲染数字导致 light DOM `innerText` 为空及 `test_p192` 诊断计数断言失败的问题，同步保持 `@number-flow/react` 滚动动画与单次无障碍播报。

### 长期文档闭环

- 已在 `docs/specs/ui_design_system.md` front matter `tasks` 清单登记 `t0377` 并补充 `.sr-only` / `aria-hidden` 契约说明。
