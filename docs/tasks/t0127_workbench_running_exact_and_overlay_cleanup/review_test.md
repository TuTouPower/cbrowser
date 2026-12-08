# Task review t127（reviewer_focus: 测试）

- task：`t127_workbench_running_exact_and_overlay_cleanup`
- spec：`docs/tasks/t127_workbench_running_exact_and_overlay_cleanup/task.md`
- diff_anchor：`4853770d27622a7753f1f51b744b6af11482e76f`
- target：`git diff 4853770d27622a7753f1f51b744b6af11482e76f`
- round：1
- reviewed_at：2026-12-05T04:45:00+08:00

## Round 1

### Findings

无

### 结论

- 本轮新发现：0 条
- 未进表的提示：无
- 总体判断：前后端测试严格遵循 TDD 先红后绿，旧 Selkies 剪贴板权限提示测试整体退役删除并在新测试中写明原因，新增用例完整覆盖多态后端 `running_exact` vs `running` 过滤契约、入口页窗口选择联动及单窗/分屏已连接画布在全权限态下零常驻浮层，满足 PASS 条件。
- 系统性 follow-up：无

### AC 复验方式

- AC-0001：TICK-VALID，re_verified。运行 `tests/unit/test_t127_running_exact_collection.py` 构造 `running`、`starting`、`stopping`、`stopped`、`error` 环境，验证 `status=running_exact` 精确返回 2 条 `running`、`status=running` 返回 3 条。
- AC-0002：TICK-VALID，re_verified。运行 `t127_workbench_entry_and_no_clipboard_overlay.test.tsx` 与 `SessionEntryPage.test.tsx`，验证入口页列表与右上角 `<WindowPicker>` 弹出选择联动通过。
- AC-0003：TICK-VALID，re_verified。运行 `t127_workbench_entry_and_no_clipboard_overlay.test.tsx`，覆盖 `split=false/true` × `prompt/denied/granted` 六种组合均断言 `sess-clipboard-hint` 为 `null`。
- AC-0004：TICK-VALID，re_verified。运行 `src/i18n.test.tsx`、`browser-session/` 全量 24 个测试文件（203 用例）、`design:lint`、`design:check`、`test:types` 及 `npm run build`（含 `verify:dist`）全部通过。

coverage = 4 / 4

reviewed_scope: 05c2577d07503835

verdict: PASS
