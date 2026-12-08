# Task review t121（reviewer_focus: 通用）

- task：`t121_workbench_unified_split_ux`
- spec：`docs/tasks/t121_workbench_unified_split_ux/task.md`
- diff_anchor：`d1548fcb8dec57d886b78d89506fe19e2b64a450`
- target：`git diff d1548fcb8dec57d886b78d89506fe19e2b64a450`
- round：1
- reviewed_at：2026-12-05T02:23:00+08:00

reviewed_scope: 8ece0247a1f4b0b7

## Findings

无

## 结论

- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：统一工作台单窗与分屏外壳重构、路由自动归一化与 Canvas 节点零重建、顶栏与响应式详情侧栏聚焦联动、双区环境切换器、多窗停止确认浮层、临时放大与专注模式分离及实屏直接布局操控均严格符合契约与 DESIGN.md 规范，代码与测试均通过独立复核。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。`src/frontend/src/features/browser-session/SessionPage.tsx:545-605` 与 `src/frontend/src/features/browser-session/session_pane.tsx:362-371` 保持单多窗共享同一外壳及稳定 Canvas 挂载树，`workbench_unified_ux.test.tsx:249-339` 实测三路径 `2->1` 自动收敛回 `/session/:id`、Canvas 引用同一且零停止请求。
- AC-0002：TICK-VALID，re_verified。`src/frontend/src/features/browser-session/SessionPage.tsx:145-169,243-274` 与 `session_pane.tsx:218-235` 实现顶栏、静音、诊断及详情侧栏随聚焦窗格实时联动与窗格级状态隔离，`workbench_unified_ux.test.tsx:341-376` 实测点击画面切换焦点与窗格级静音/诊断隔离。
- AC-0003：TICK-VALID，re_verified。`src/frontend/src/features/browser-session/EnvironmentSwitcher.tsx:167-297` 与 `workbench_state.ts:81-101` 实现「当前工作台窗口（切焦点）」与「其他环境（原位替换聚焦格）」双区行为，`workbench_unified_ux.test.tsx:388-430` 实测切焦点与原位替换且其余窗格连接不重建。
- AC-0004：TICK-VALID，re_verified。`src/frontend/src/features/browser-session/SessionPage.tsx:65-85,487-534` 与 `SessionDetailsPanel.tsx:163-179` 实现多窗聚焦抬头、`>=1280px` 停靠与 `<1280px` 悬浮覆盖抽屉及 `localStorage` 持久化，`workbench_unified_ux.test.tsx:352-386` 完整验证。
- AC-0005：TICK-VALID，re_verified。`src/frontend/src/features/browser-session/SessionHeader.tsx:206-247` 在多窗下锚定弹出确认浮层并仅在确认后停止当前聚焦环境、单窗保持一键停止，`workbench_unified_ux.test.tsx:431-448` 与 `SessionHeader.test.tsx` 实测通过。
- AC-0006：TICK-VALID，re_verified。`src/frontend/src/features/browser-session/SessionPage.tsx:275-293,307-325` 与 `session_pane.tsx:449-560` 将窗格临时放大（隐藏其余窗格保活并保留顶栏/详情栏与还原提示）与专注模式（隐藏导航/顶栏/详情栏、忽略 Esc、顶部热区退出）清晰解耦，`workbench_unified_ux.test.tsx:450-489` 实测通过。
- AC-0007：TICK-VALID，re_verified。`src/frontend/src/features/browser-session/SessionPage.tsx:369-485`、`workbench_layout.ts:199-295`、`layout_picker.tsx` 及已删除的 `layout_editor.tsx` 实现实屏分隔线拖动/双击均分/键盘步进、标题栏拖拽交换与四边停靠预览及轻量预设浮层，`workbench_unified_ux.test.tsx:491-594` 与 `workbench_controls.test.tsx:69-95` 实测通过。
- AC-0008：TICK-VALID，re_verified。`src/frontend/src/features/browser-session/window_picker.tsx`、`layout_picker.tsx` 与 `src/frontend/src/i18n.tsx` 完整覆盖中英文文案、搜索与 1–6 窗约束，`design:lint`（0 error / 0 warning）、`design:check`、`test:types`、Vitest 套件与 Vite 生产构建全部通过。

coverage = 8 / 8

verdict: PASS
