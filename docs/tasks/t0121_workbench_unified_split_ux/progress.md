---
tid: "t0121"
slug: "workbench_unified_split_ux"
title: "工作台统一分屏外壳与直接布局交互重构"
kind: "entry"
created_at: "2026-12-04T22:26:53+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0121_workbench_unified_split_ux"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "d1548fcb8dec57d886b78d89506fe19e2b64a450"
spec_source_sha: "d1548fcb8dec57d886b78d89506fe19e2b64a450"
depends_on: ""
conflicts_with: ""
spec: "ui_design_system,webrtc_remote_display"
note: "来源 2026-12-04 用户反馈：统一工作台单窗与分屏外壳，修复分屏丢失顶栏与详情侧栏、减至单窗回不去单窗及布局交互过重问题"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 按 TDD 先红后绿先行更新 `workbench_controls.test.tsx` 并新建 `workbench_unified_ux.test.tsx` 覆盖 `AC-001`..`AC-008`，确认红灯后落地统一工作台架构。
- 重构 `SessionPage.tsx` 与 `session_pane.tsx` 为单一统一工作台（Single Unified Workbench）：将 `SessionHeader`、`SessionDetailsPanel` 与 `FocusModeToolbar` 提升至统一舞台外壳，保持各 `SessionPane`（及底层 `NativeSurfaceCanvas`）在 `1..6` 格、临时放大/还原、专注模式与单多窗路由互切间树层级与 key 完全稳定（零重挂载），并在成员数降为 `1` 时自动归一化至 `/session/:remainingId`。
- 升级 `EnvironmentSwitcher.tsx`（多窗双区：切换焦点 vs 原位替换当前聚焦格）、`SessionHeader.tsx`（多窗锚定停止确认浮层、单窗一键停止）、`SessionDetailsPanel.tsx`（聚焦抬头 + `>=1280px` 停靠 / `<1280px` 多窗悬浮覆盖抽屉）、`window_picker.tsx` 与 `layout_picker.tsx`（均改为锚定 `Popover` 并彻底删除旧弹窗 `layout_editor.tsx`），在实屏画布直接提供分隔线指针拖拽/双击均分/方向键步进与窗格标题栏中央交换/四边停靠落点预览。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-05T02:05:00+08:00)

Round 1 零 finding

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`npm run design:lint`（0 error / 0 warning）、`npm run design:check`、`npm run test:types`、`npx vitest run src/features/browser-session/ src/next_workbench/ src/i18n.test.tsx`（全量工作台与会话单测通过）及 Vite 生产构建通过
- 黑盒：通过真实 React Router + API stub 集成测试验证 1->2->1 三路径自动归一化与 Canvas 零重建、焦点联动、切换器双区、窄屏抽屉、多窗停止确认、临时放大 vs 专注模式分离、实屏分隔线三方式调比例与拖拽交换/四边停靠及中英双语文案
- review：`review_general.md` PASS（Round 1）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 完成工作台单窗与分屏外壳统一重构、路由自动归一化、顶栏与响应式详情侧栏焦点联动、极简窗头与放大/专注分离，以及实屏分隔线与拖拽停靠直接布局操控。

### 长期文档闭环

- specs_index: `docs/specs/ui_design_system.md` 与 `docs/specs/webrtc_remote_display.md` front matter `tasks` 均已登记 `t121`，并同步更新 `docs/blueprint/frontend.md`。
