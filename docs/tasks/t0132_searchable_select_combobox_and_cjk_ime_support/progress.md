---
tid: "t0132"
slug: "searchable_select_combobox_and_cjk_ime_support"
title: "重构可搜索下拉框焦点模型并统一全局搜索输入中文输入法合成契约"
kind: "entry"
created_at: "2026-12-06T03:43:20+08:00"
created_at_source: "git-backfill"
status: "done"
delivery_mode: "standard"
resolution: ""
branch: "t0132_searchable_select_combobox_and_cjk_ime_support"
worktree: ""
review_level: "single"
review_limit: "5"
verify_limit: "5"
diff_anchor: "8d381e8586e3beb4b0eadd97c46227cac04bd9d7"
spec_source_sha: "8d381e8586e3beb4b0eadd97c46227cac04bd9d7"
depends_on: ""
conflicts_with: ""
spec: "ui_design_system"
note: "来源 p210：脱离下拉框内部抢焦模型，保持搜索框恒定焦点，并在全局搜索与组合框内建 CJK IME 合成态缓冲与按键隔离"
---

# Task 进展

front matter 只经 `task.py` 修改；reviewer 只写对应 `review_*.md`。

## 实施笔记

执行期记录关键步骤、决策、验证、阻塞和用户批准的新轮次上限。

创建期不预测实施步骤。只记有追溯价值的内容；无事项时写“无”。

- 按 TDD 先红后绿在 `src/frontend/src/shared/ui/t132_cjk_ime_and_searchable_select.test.tsx` 建立中文输入法（`compositionstart` -> 预编辑 `input` -> 合成态按键 -> `compositionend`）与虚拟高亮契约测试；按 `AGENTS.md` 测试铁律整体删除 `SearchableSelect.test.tsx` 中锁死旧版将 DOM 焦点移出 `<input>` 的失效旧用例并写明归因。
- 将 `src/frontend/src/shared/ui/SearchableSelect.tsx` 迁移至 `@radix-ui/react-popover` + `aria-activedescendant` 虚拟高亮组合框，消除 `@radix-ui/react-select` 在已选项过滤卸载或指针划过时强夺 `<input>` 焦点导致微信/系统中文输入法合成中断的根因，并同步修正 `TimezoneCombobox` 打开时浮层抢焦与 `event.detail.originalEvent.target` 外部点击判据。
- 在 `src/frontend/src/shared/ui/Input.tsx` 的 `SearchField` 中内建 CJK IME 草稿缓冲与 `useLayoutEffect` + `pendingEmitsRef` 受控回显队列（兼容 React Router `startTransition` 延迟回显与外部一键清空），并在 `Dialog`、`Popover`、`SearchableSelect`、`MoveGroupMenu` 与 `TimezoneCombobox` 全链路隔离合成态控制键（含捕获阶段 `Escape`）。
- 运行 `tests/e2e` 时遇到的旧用例历史漂移核对确认已存在既有待办 `p207` 与 `p208`，未混入旁支修改。

## Review 处置

每个结构化 finding 一行。`已修` 表示本 task 已修复；`遗留` 必须指向 `pNNN` 或 follow-up tid；`撤回` 必须写清理由。critical/important 未解决时不得 PASS。

### Round 1 (2026-12-06T04:32:09+08:00)

|finding_id|severity|status|rationale|fix_ref|
|---|---|---|---|---|
|t0132_gen_f0001|critical|已修|移除渲染期 ref 读写与提前改写 syncedPropRef，改用 useLayoutEffect + pendingEmitsRef 队列区分 TransitionLane 延迟回显与真正外部重置，并保留 SyntheticEvent 原型链|src/frontend/src/shared/ui/Input.tsx:108-194|
|t0132_gen_f0002|important|已修|修复触发器二次点击被尾随 click 重开、用 interactedOutsideRef 与 openRef 防止外部点击或零延时重开时抢焦，并在开关切换时重置 pickedByMouseUpRef|src/frontend/src/shared/ui/SearchableSelect.tsx:51-162|
|t0132_gen_f0003|important|已修|在 DialogPrimitive.Content 挂载 preventDismissWhileImeComposing 并为 Input 维护 data-ime-composing，防止弹窗内组合框列表收起或普通输入框组词时按 Escape 误关弹窗|src/frontend/src/shared/ui/Dialog.tsx:43|
|t0132_gen_f0004|important|已修|移除依赖 filtered 引用重算的 useEffect，改为仅在打开弹层时定位已选项索引、在搜索词变化时置零，父组件重绘不再重置当前高亮项|src/frontend/src/shared/ui/SearchableSelect.tsx:79-95|
|t0132_gen_f0005|minor|已修|补齐 SearchableSelect ArrowDown 后再 ArrowUp 的虚拟高亮断言，以及 TimezoneCombobox 合成态 ArrowUp/Home/End 按键隔离断言|src/frontend/src/shared/ui/SearchableSelect.test.tsx:133-138|

### Round 2 (2026-12-06T04:46:59+08:00)

Round 2 零 finding。

## 收尾报告

### 验收与验证

- task：[`task.md`](task.md)
- 结果：全部满足
- 测试：`scripts/run_gates.sh` 全绿（`protocol_drift_check`、`requirements_check`、`contract` 394 条、`unit` 602 条、`integration` 10 条、`design:lint` 0 error / 0 warning、`design:check`、`frontend_test` 102 文件 812 条、`frontend_build` + `verify:dist` 全部通过）
- 黑盒：真实单核 ASGI + 生产构建产物 `src/frontend/dist` + 真实无头 Chromium E2E（`tests/e2e/test_t132_real_browser_ime_e2e.py` 与 `tests/e2e/test_t131_real_browser_ui_e2e.py` 共 3 条全部通过，验证工具栏搜索框连续输入/插字/中文合成不抖动 URL，以及编辑环境代理下拉中文输入法全链路 `0` 次 `blur` 并成功选值保存）
- review：`single` 级独立通用评审（[`review_general.md`](review_general.md)）Round 1 检出 5 条 finding 全部修复闭环，Round 2 复审 0 新发现，`verdict: PASS`（`reviewed_scope: 668398e528f1a2df`，`coverage = 4 / 4`）
- AC 判定：见 `task.md` 行内打勾

### 结果摘要

- 将共享 `SearchableSelect` 重构为基于 `Popover` + `aria-activedescendant` 的恒保搜索框焦点组合框，一次性修复全站全部 6 处可搜索下拉框在微信/系统中文输入法下首字母失焦打断组词的问题，保持外部签名零破坏。
- 在共享 `SearchField` 统一建立 CJK 输入法合成草稿缓冲与 `TransitionLane` 安全回显对账机制，并在 `Dialog`、`Popover`、`SearchableSelect`、`MoveGroupMenu`、`TimezoneCombobox` 补齐捕获与冒泡双阶段合成态控制键隔离。
- 遗留观察引用：既有 `tests/e2e` 旧用例历史漂移见 `p207`、`p208`。

### 长期文档闭环

- 已在 `docs/specs/ui_design_system.md` front matter `tasks` 清单登记 `t132`，并在第 2.3 节补充 `SearchableSelect` 焦点锁定组合框模型及 `SearchField` / `Dialog` / `Popover` 统一 CJK 输入法合成缓冲与按键隔离契约。
